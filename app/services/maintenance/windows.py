"""Rebuild closed `usage_windows` rows after events move or get recosted.

`UsageWindow` rows are a frozen archive — one row per grain, written exactly
once when a window's authoritative `reset_at` advances past its end, never
updated in place (see the model docstring in `app/models/db.py`). A repair
that changes which events fall in a window (a reassign, a merge) or their
cost (a recost) has to delete the stale rows and replay `close_window` to
get correct totals — but the window's own scrape-time metadata
(`limit_value`, `pct_used`) isn't recoverable from `usage_events`, so it must
be captured before the delete and threaded back in, and the delete and the
replay of one window must commit together. Each grain keeps its row id,
because the account-merge journal names the rows it moved by id.
"""

from __future__ import annotations

from datetime import datetime

from sqlmodel import Session, col, delete, select

from app.models.db import UsageWindow
from app.services.maintenance.retry import INITIAL_BACKOFF, MAX_RETRIES, retry_on_lock
from app.services.period_rollups import totals_match
from app.services.window_closer import close_window, window_totals

_WindowKey = tuple[str, str, str, datetime, datetime, str, str]
_WindowMeta = tuple[float | None, float | None]


def _index_by_identity(rows: list[UsageWindow]) -> dict[_WindowKey, _WindowMeta]:
    """Group by the 7-tuple window identity, preferring the all-grains
    (model_id='', sidecar_id='') row for the limit/pct metadata to restore."""
    index: dict[_WindowKey, _WindowMeta] = {}
    for w in rows:
        key = (
            w.provider_id,
            w.account_id,
            w.window_type,
            w.window_start,
            w.window_end,
            w.series_model_id,
            w.series_variant,
        )
        if w.model_id == "" and w.sidecar_id == "":
            index[key] = (w.limit_value, w.pct_used)
        else:
            index.setdefault(key, (w.limit_value, w.pct_used))
    return index


def _replay(
    session: Session,
    index: dict[_WindowKey, _WindowMeta],
    *,
    max_retries: int = MAX_RETRIES,
    initial_backoff: float = INITIAL_BACKOFF,
) -> None:
    """Delete and recreate each window identity in its own transaction.

    A window's `limit_value`/`pct_used` exist nowhere but in its rows, so the
    delete must never be committed without the replacement: whatever stops the
    run, every window is either rebuilt or still as it was. The writer lock is
    released between identities, so ingest is not held up for the whole run.
    """
    for (pid, aid, wtype, start, end, series_model_id, series_variant), (lv, pu) in index.items():

        def _rebuild_single() -> None:
            # The delete comes first so the transaction takes the write lock
            # before close_window's SELECT (no read->write escalation).
            deleted = session.exec(
                delete(UsageWindow)
                .where(
                    col(UsageWindow.provider_id) == pid,
                    col(UsageWindow.account_id) == aid,
                    col(UsageWindow.window_type) == wtype,
                    col(UsageWindow.window_start) == start,
                    col(UsageWindow.window_end) == end,
                    col(UsageWindow.series_model_id) == series_model_id,
                    col(UsageWindow.series_variant) == series_variant,
                )
                .returning(
                    col(UsageWindow.id),
                    col(UsageWindow.model_id),
                    col(UsageWindow.sidecar_id),
                )
            ).all()
            close_window(
                session,
                provider_id=pid,
                account_id=aid,
                window_type=wtype,
                window_start=start,
                window_end=end,
                series_model_id=series_model_id,
                series_variant=series_variant,
                limit_value=lv,
                pct_used=pu,
                row_ids={(model_id, sidecar_id): i for i, model_id, sidecar_id in deleted},
            )
            session.commit()
            session.expunge_all()

        try:
            retry_on_lock(
                _rebuild_single,
                session=session,
                action_desc=f"rebuild window {pid}/{aid} {wtype} {start}",
                max_retries=max_retries,
                initial_backoff=initial_backoff,
            )
        except BaseException:
            # Undo the uncommitted delete, so no caller can commit it.
            session.rollback()
            raise


def count_windows_for_providers(session: Session, providers: list[str] | None) -> int:
    """Read-only preview of `rebuild_windows_for_providers` — the number of
    distinct window identities it would attempt, without writing anything.
    """
    stmt = select(UsageWindow)
    if providers:
        stmt = stmt.where(UsageWindow.provider_id.in_(providers))  # type: ignore[attr-defined]
    return len(_index_by_identity(list(session.exec(stmt).all())))


def rebuild_windows_for_providers(
    session: Session,
    providers: list[str] | None,
    *,
    max_retries: int = MAX_RETRIES,
    initial_backoff: float = INITIAL_BACKOFF,
) -> int:
    """Rebuild every closed window for the given providers (`None` = all).

    Replaces each window identity in scope in its own transaction (see
    `_replay`). Caller commits beforehand if needed; this function commits
    internally. Returns the number of distinct window identities rebuilt.
    """
    stmt = select(UsageWindow)
    if providers:
        stmt = stmt.where(col(UsageWindow.provider_id).in_(providers))
    index = _index_by_identity(list(session.exec(stmt).all()))
    session.commit()
    session.expunge_all()  # drop identity-mapped rows the SELECT above loaded

    _replay(session, index, max_retries=max_retries, initial_backoff=initial_backoff)
    return len(index)


def rebuild_windows_overlapping(
    session: Session,
    *,
    provider_id: str,
    account_ids: list[str],
    ts_min: datetime,
    ts_max: datetime,
    max_retries: int = MAX_RETRIES,
    initial_backoff: float = INITIAL_BACKOFF,
) -> int:
    """Rebuild only the closed windows overlapping `[ts_min, ts_max]` for one
    provider across the given accounts (e.g. a source and a target account
    in a reassign/merge). Cheaper than `rebuild_windows_for_providers` when
    only a bounded slice of history moved. Returns the number of window
    identities rebuilt.
    """
    stmt = select(UsageWindow).where(
        col(UsageWindow.provider_id) == provider_id,
        col(UsageWindow.account_id).in_(account_ids),
        col(UsageWindow.window_start) <= ts_max,
        col(UsageWindow.window_end) > ts_min,
    )
    index = _index_by_identity(list(session.exec(stmt).all()))
    session.commit()
    session.expunge_all()

    _replay(session, index, max_retries=max_retries, initial_backoff=initial_backoff)
    return len(index)


def _matches_events(session: Session, key: _WindowKey, rows: list[UsageWindow]) -> bool:
    provider_id, account_id, _wtype, start, end, _series_model_id, _series_variant = key
    expected = window_totals(
        session,
        provider_id=provider_id,
        account_id=account_id,
        window_start=start,
        window_end=end,
    )
    stored = {(w.model_id, w.sidecar_id): w for w in rows}
    return stored.keys() == expected.keys() and all(
        totals_match(name, value, getattr(stored[grain], name))
        for grain, totals in expected.items()
        for name, value in totals.items()
    )


def rebuild_stale_windows(
    session: Session,
    *,
    providers: list[str],
    account_ids: list[str] | None = None,
    max_retries: int = MAX_RETRIES,
    initial_backoff: float = INITIAL_BACKOFF,
) -> int:
    """Rebuild the closed windows whose stored totals differ from `usage_events`.

    Finds what an interrupted repair left behind, and writes nothing when every
    window matches. Commits internally; returns the number of window identities
    rebuilt.
    """
    stmt = select(UsageWindow).where(col(UsageWindow.provider_id).in_(providers))
    if account_ids is not None:
        stmt = stmt.where(col(UsageWindow.account_id).in_(account_ids))
    by_identity: dict[_WindowKey, list[UsageWindow]] = {}
    for w in session.exec(stmt):
        key = (
            w.provider_id,
            w.account_id,
            w.window_type,
            w.window_start,
            w.window_end,
            w.series_model_id,
            w.series_variant,
        )
        by_identity.setdefault(key, []).append(w)
    stale = [
        w
        for key, rows in by_identity.items()
        if not _matches_events(session, key, rows)
        for w in rows
    ]
    index = _index_by_identity(stale)
    session.commit()
    session.expunge_all()

    _replay(session, index, max_retries=max_retries, initial_backoff=initial_backoff)
    return len(index)
