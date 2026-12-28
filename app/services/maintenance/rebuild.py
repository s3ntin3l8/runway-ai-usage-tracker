"""Rebuild of the derived tables that a partially applied repair left behind.

`rebuild_stale_derived` finds its scope by comparing the derived tables with
`usage_events`, so running a repair again completes one that was killed before
its rebuild. `rebuild_pairs_best_effort` covers a repair that raises:

A repair that writes events in batches can die half-way: the batches that were
committed are stored, but the rollups and windows were only rebuilt *after*
the last batch, so they lag until the next successful run. This module
rebuilds them for the pairs that were committed.

It never raises. The caller is in a `finally` block after a failed repair, and
the original failure is what the caller must see — a rebuild that fails too
is logged and swallowed, never allowed to mask it.
"""

from __future__ import annotations

import logging

from sqlmodel import Session, col, select

from app.models.db import UsageEvent, UsagePeriodRollup
from app.services.maintenance.windows import (
    rebuild_stale_windows,
    rebuild_windows_for_providers,
)
from app.services.period_rollups import rebuild_rollups_for_pairs, rollups_match_events

logger = logging.getLogger(__name__)


def rebuild_pairs_best_effort(
    session: Session,
    pairs: set[tuple[str, str]],
    *,
    action_desc: str,
) -> bool:
    """Rebuild the rollups and windows of `pairs`; never raise.

    Returns whether the rebuild succeeded. The session may still hold the
    failed batch's transaction, so it is rolled back first.
    """
    if not pairs:
        return True
    try:
        session.rollback()
        rebuild_rollups_for_pairs(session, pairs)
        session.commit()
        rebuild_windows_for_providers(session, sorted({p for p, _a in pairs}))
    except Exception as exc:  # noqa: BLE001 — the original failure must win
        logger.warning(
            "Could not rebuild the rollups and windows of %s after a failed repair: %s",
            action_desc,
            exc,
        )
        return False
    return True


def rebuild_stale_derived(
    session: Session,
    *,
    providers: list[str],
    account_ids: list[str] | None = None,
) -> tuple[int, int]:
    """Rebuild the rollups and windows that differ from `usage_events`.

    Scope is the given providers, narrowed to `account_ids` if set. Pairs that
    only have rollup rows left (every event moved or deleted) are included.
    Writes nothing when everything matches. Commits internally; returns
    `(rollup pairs rebuilt, window identities rebuilt)`.
    """
    pairs: set[tuple[str, str]] = set()
    for model in (UsageEvent, UsagePeriodRollup):
        stmt = select(model.provider_id, model.account_id).where(
            col(model.provider_id).in_(providers)
        )
        if account_ids is not None:
            stmt = stmt.where(col(model.account_id).in_(account_ids))
        pairs.update((p, a) for p, a in session.exec(stmt.distinct()))
    stale = {pair for pair in pairs if not rollups_match_events(session, *pair)}
    session.commit()  # end the read, so the rebuild starts as a write
    if stale:
        rebuild_rollups_for_pairs(session, stale)
        session.commit()
    windows = rebuild_stale_windows(session, providers=providers, account_ids=account_ids)
    return len(stale), windows
