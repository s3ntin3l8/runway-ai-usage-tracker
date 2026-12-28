"""Window-close aggregation.

Detects when a provider's authoritative reset_at has advanced and captures
the just-closed window's final totals into usage_windows.

Each window-close emits the cartesian product:
  - ('', '')          all-models / all-sidecars rollup
  - (model, '')       per-model rollups (one per distinct non-empty model_id)
  - ('', sidecar)     per-sidecar rollups (one per distinct sidecar_id)
  - (model, sidecar)  full breakdown cells

All inserts are idempotent via UNIQUE constraint + IntegrityError catch.

Session contract: caller owns commit. close_window never commits or rolls back
the outer session — it uses per-row SAVEPOINTs (begin_nested) to absorb
IntegrityError on duplicate inserts without disturbing the caller's transaction.
"""

import json
import logging
from datetime import datetime, timedelta

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app.core.date_utils import parse_iso8601_utc
from app.models.db import LatestUsage, UsageEvent, UsageWindow

logger = logging.getLogger(__name__)

WINDOW_DURATION: dict[str, timedelta] = {
    "session": timedelta(hours=5),
    "daily": timedelta(days=1),
    "weekly": timedelta(days=7),
    "monthly": timedelta(days=30),
}


def window_totals(
    session: Session,
    *,
    provider_id: str,
    account_id: str,
    window_start: datetime,
    window_end: datetime,
) -> dict[tuple[str, str], dict]:
    """The totals ``close_window`` writes, keyed by ``(model_id, sidecar_id)`` grain."""
    # Summarize the smallest grain in SQLite. Loading every UsageEvent also
    # materializes raw_json and ORM state: a busy monthly window can otherwise
    # consume hundreds of MiB just to sum a few numeric columns.
    model = func.coalesce(UsageEvent.model_id, "")
    sidecar = func.coalesce(UsageEvent.sidecar_id, "")
    groups = list(
        session.execute(
            select(  # type: ignore[call-overload]
                model,
                sidecar,
                func.count(),
                func.sum(UsageEvent.tokens_input),
                func.sum(UsageEvent.tokens_output),
                func.sum(UsageEvent.tokens_cache_read),
                func.sum(UsageEvent.tokens_cache_create),
                func.sum(UsageEvent.tokens_reasoning),
                func.sum(UsageEvent.cost_usd),
            )
            .where(
                UsageEvent.provider_id == provider_id,
                UsageEvent.account_id == account_id,
                UsageEvent.ts >= window_start,
                UsageEvent.ts < window_end,
                UsageEvent.kind != "error",
            )
            .group_by(model, sidecar)
        )
    )

    # Aggregate at the different grains
    # grain_key: (model_id, sidecar_id) -> {msgs, tokens_input, ...}
    agg: dict[tuple[str, str], dict] = {}

    def _ensure(key: tuple[str, str]) -> dict:
        if key not in agg:
            agg[key] = {
                "msgs": 0,
                "tokens_input": 0,
                "tokens_output": 0,
                "tokens_cache_read": 0,
                "tokens_cache_create": 0,
                "tokens_reasoning": 0,
                "cost_usd": 0.0,
            }
        return agg[key]

    for model_id, sidecar_id, msgs, ti, to, tcr, tcc, tr, cost in groups:
        grains: list[tuple[str, str]] = [
            ("", ""),
            (model_id, ""),
            ("", sidecar_id),
            (model_id, sidecar_id),
        ]
        # deduplicate (e.g. when model is "" the first two grains are identical)
        seen: dict[tuple[str, str], None] = {}
        for g in grains:
            seen[g] = None

        for key in seen:
            totals = _ensure(key)
            totals["msgs"] += msgs
            totals["tokens_input"] += ti
            totals["tokens_output"] += to
            totals["tokens_cache_read"] += tcr
            totals["tokens_cache_create"] += tcc
            totals["tokens_reasoning"] += tr
            totals["cost_usd"] += cost

    return agg


def close_window(  # noqa: PLR0913 -- window closer aggregates across all grain dimensions and scrape metadata
    session: Session,
    *,
    provider_id: str,
    account_id: str,
    window_type: str,
    window_start: datetime,
    window_end: datetime,
    series_model_id: str = "",
    series_variant: str = "",
    limit_value: float | None = None,
    pct_used: float | None = None,
    row_ids: dict[tuple[str, str], int] | None = None,
) -> int:
    """Aggregate usage_events in [window_start, window_end) and write usage_windows rows.

    Inserts rows for: ('', ''), ({model}, ''), ('', {sidecar}), ({model}, {sidecar}).
    Returns total rows inserted (idempotent via UNIQUE constraint, returns 0 on replay).

    `kind="error"` events are skipped — they represent provider failures, not
    billable usage. This matches event_ingestor, which also excludes them from
    period rollups, keeping window totals consistent with rollup sums.

    ``row_ids`` maps a ``(model_id, sidecar_id)`` grain to the row id it must
    take: a rebuild replaces rows the merge journal names by id.
    """
    agg = window_totals(
        session,
        provider_id=provider_id,
        account_id=account_id,
        window_start=window_start,
        window_end=window_end,
    )

    # Write rows — one per grain, idempotent via SAVEPOINT + IntegrityError catch.
    # Caller owns commit for inserted rows.
    # Grains with a given id go first: an id the database picks could otherwise
    # take one of theirs.
    row_ids = row_ids or {}
    inserted = 0
    for (model_id, sidecar_id), totals in sorted(
        agg.items(), key=lambda item: item[0] not in row_ids
    ):
        row = UsageWindow(
            id=row_ids.get((model_id, sidecar_id)),
            provider_id=provider_id,
            account_id=account_id,
            window_type=window_type,
            window_start=window_start,
            window_end=window_end,
            series_model_id=series_model_id,
            series_variant=series_variant,
            model_id=model_id,
            sidecar_id=sidecar_id,
            msgs=totals["msgs"],
            tokens_input=totals["tokens_input"],
            tokens_output=totals["tokens_output"],
            tokens_cache_read=totals["tokens_cache_read"],
            tokens_cache_create=totals["tokens_cache_create"],
            tokens_reasoning=totals["tokens_reasoning"],
            cost_usd=totals["cost_usd"],
            limit_value=limit_value,
            pct_used=pct_used,
        )
        try:
            with session.begin_nested():
                session.add(row)
                session.flush()
            inserted += 1
        except IntegrityError:
            # Duplicate — SAVEPOINT already rolled back; skip this grain
            continue

    return inserted


def maybe_close_previous_window(
    session: Session,
    *,
    existing: LatestUsage | None,
    provider_id: str,
    account_id: str,
    window_type: str,
    new_reset_at: datetime,
) -> int:
    """Detect if the previous window has closed and archive it into usage_windows.

    Compares new_reset_at against the reset_at stored in existing.card_json.
    If new_reset_at is strictly later (and window_type is a known duration),
    calls close_window() to capture the just-closed window's final totals.

    Returns the number of usage_windows rows inserted (0 if no window closed).

    Window types not in WINDOW_DURATION (e.g. weekly_sonnet, weekly_design)
    are intentionally skipped — they are covered as per-model rows inside the
    standard weekly close, and we have no authoritative duration for them.
    """
    if existing is None or not existing.card_json:
        return 0
    if window_type not in WINDOW_DURATION:
        return 0

    try:
        existing_data = json.loads(existing.card_json)
        existing_reset_str = existing_data.get("reset_at")
        if not existing_reset_str:
            return 0

        existing_reset_dt = parse_iso8601_utc(existing_reset_str)

        # Provider reset_at can jitter by sub-second/sub-minute amounts between
        # polls (e.g. Anthropic reports a drifting weekly resets_at that
        # oscillates ~±2s around the true boundary). A real rollover advances
        # reset_at by ~one full window duration; ignore anything smaller so
        # jitter does not spawn spurious closes (each of which would otherwise
        # write a distinct usage_windows row past the microsecond-precision
        # UNIQUE constraint). `<=` also covers reset_at going backwards.
        if new_reset_at - existing_reset_dt <= WINDOW_DURATION[window_type] / 2:
            return 0  # reset_at has not meaningfully advanced — no window closed

        # Previous window closed at existing_reset_dt
        window_start = existing_reset_dt - WINDOW_DURATION[window_type]
        return close_window(
            session,
            provider_id=provider_id,
            account_id=account_id,
            window_type=window_type,
            window_start=window_start,
            window_end=existing_reset_dt,
            series_model_id=existing.model_id or "",
            # LatestUsage normalizes absent variants to the explicit `default`
            # key. Keep that distinct from empty series identity on legacy
            # UsageWindow rows.
            series_variant=existing.variant or "default",
            limit_value=existing_data.get("limit_value"),
            pct_used=existing_data.get("pct_used"),
        )
    except (json.JSONDecodeError, ValueError, KeyError) as e:
        logger.debug(f"Window-close check skipped for {provider_id}/{account_id}: {e}")
        return 0
