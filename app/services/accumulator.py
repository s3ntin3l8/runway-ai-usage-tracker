# app/services/accumulator.py
import json
import logging
from datetime import UTC, datetime

from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, delete, select

from app.core.date_utils import parse_iso8601_utc
from app.services import accumulator_upsert
from app.services.latest_usage_cards import (
    contribution_source_id,
    is_error_card_json,
    merge_card_json,
    parse_source_id,
)
from app.services.latest_usage_contributions import (
    backfill_latest_usage_contributions,
    mark_latest_usage_source_stale,
    prune_orphan_latest_usage_contributions,
    rebuild_latest_usage_slot,
    reconcile_latest_usage_snapshot,
    upsert_contribution,
)

# Re-exported so existing imports from app.services.accumulator keep working.
# A patch must target the module whose code reads the name, which is not
# necessarily this one.
__all__ = [
    "upsert_contribution",
    "backfill_latest_usage_contributions",
    "contribution_source_id",
    "evict_orphan_error_rows",
    "is_error_card_json",
    "mark_latest_usage_source_stale",
    "merge_card_json",
    "parse_source_id",
    "prune_orphan_latest_usage_contributions",
    "prune_stale_latest_usage",
    "reconcile_latest_usage_snapshot",
    "record_quota_snapshot",
    "upsert_latest_usage",
]

logger = logging.getLogger(__name__)

# Keep ORM model imports inside persistence functions so importing the
# accumulator during application startup does not eagerly register DB models.


def record_quota_snapshot(
    session: Session,
    *,
    provider_id: str,
    account_id: str,
    window_type: str,
    variant: str,
    model_id: str,
    pct_used: float,
    reset_at=None,
) -> None:
    """Append a quota snapshot row. Silently ignores same-minute duplicates."""
    from app.models.db import QuotaSnapshot

    # Normalize to match the column default ("") so the forecast read side
    # (which uses `card.variant or ""`) can find these rows.
    # LatestUsage writes "default" as a sentinel, but QuotaSnapshot doesn't need it.
    variant = "" if variant in ("default", None) else variant

    # Truncate to the minute so that a sidecar push followed immediately by a
    # server-side poller wake (both within the same minute) don't produce two
    # identical-looking rows in the history table.
    ts = datetime.now(UTC).replace(second=0, microsecond=0)
    try:
        with session.begin_nested():
            session.add(
                QuotaSnapshot(
                    provider_id=provider_id,
                    account_id=account_id,
                    window_type=window_type,
                    variant=variant,
                    model_id=model_id,
                    ts=ts,
                    pct_used=pct_used,
                    reset_at=reset_at,
                )
            )
    except IntegrityError:
        # Unique constraint = same-minute duplicate, safe to ignore. Any
        # other DB error (connection drop, schema mismatch) should bubble
        # up so the caller can log it loudly instead of hiding silently.
        pass


def _write_contribution(session: Session, prepared: accumulator_upsert.PreparedLatestUsage) -> None:
    """Record this source's card and rebuild the merged slot."""
    if prepared.is_error:
        return
    card = prepared.card
    canonical_account_id = prepared.canonical_account_id
    try:
        upsert_contribution(
            session,
            source_id=prepared.contribution_source_id,
            card=card,
            account_id=canonical_account_id,
            card_json=prepared.incoming_partial,
        )
        rebuild_latest_usage_slot(
            session,
            provider_id=card.provider_id,
            account_id=canonical_account_id,
            window_type=card.window_type,
            variant=prepared.variant,
            model_id=prepared.model_id,
        )
    except Exception as exc:
        logger.warning(
            "LatestUsage contribution write failed for %s/%s/%s: %s",
            card.provider_id,
            canonical_account_id,
            card.window_type,
            exc,
        )


def _append_quota_snapshot(
    session: Session, prepared: accumulator_upsert.PreparedLatestUsage
) -> None:
    """Append a quota snapshot when the card carries a usable percentage."""
    card = prepared.card
    # Append quota snapshot for % used history (only when quota data is present).
    # Derive pct_used from used_value when unit_type=percent (e.g. Claude web scraper)
    # or from used_value/limit_value ratio when both are present.
    effective_pct = card.pct_used
    if effective_pct is None and card.used_value is not None:
        if card.unit_type == "percent":
            effective_pct = card.used_value
        elif card.limit_value and card.limit_value > 0:
            effective_pct = (card.used_value / card.limit_value) * 100.0

    if effective_pct is not None:
        reset_at_dt = None
        if card.reset_at:
            try:
                reset_at_dt = parse_iso8601_utc(card.reset_at)
            except Exception:
                logger.debug("Failed to parse reset_at for snapshot", exc_info=True)
        record_quota_snapshot(
            session,
            provider_id=card.provider_id,
            account_id=prepared.canonical_account_id,
            window_type=card.window_type,
            variant=prepared.variant,
            model_id=prepared.model_id,
            pct_used=effective_pct,
            reset_at=reset_at_dt,
        )


def upsert_latest_usage(
    session: Session,
    card_dict: dict,
    *,
    sidecar_id_override: str | None = None,
    source_id: str | None = None,
) -> None:
    """Upsert a card dict into LatestUsage, merging with any existing row.

    This is the canonical write path shared by the background poller and the
    /fleet/ingest endpoint. Both paths must stay in sync — add features here,
    not in callers.

    Includes:
    - resolve_account_id canonicalisation
    - window-close detection (maybe_close_previous_window)
    - stale raw-account-id row eviction
    - begin_nested savepoint so a single bad card can't abort the caller's
      transaction

    Args:
        session:            Active SQLModel Session (caller owns commit).
        card_dict:          Raw dict (e.g. LimitCard.model_dump(exclude_none=True)).
        sidecar_id_override: Override for sidecar_id column; falls back to
                            card_dict["sidecar_id"] then "local".
    """
    card = accumulator_upsert.validate_card(card_dict)
    if card is None:
        return
    prepared = accumulator_upsert.canonicalize_account(
        session,
        card,
        sidecar_id_override=sidecar_id_override,
        source_id=source_id,
    )
    if accumulator_upsert.error_card_is_suppressed(session, prepared):
        return
    if not accumulator_upsert.savepoint_upsert(session, prepared):
        return
    _write_contribution(session, prepared)
    accumulator_upsert.evict_stale_raw_account(session, prepared)
    accumulator_upsert.evict_superseded_error_rows(session, prepared)
    accumulator_upsert.evict_stale_aggregate_error(session, prepared)
    _append_quota_snapshot(session, prepared)


def prune_stale_latest_usage(
    session: Session,
    batch_keys: dict[tuple[str, str], set[tuple[str, str, str]]],
) -> int:
    """Delete latest_usage rows that the sidecar no longer reports AND whose
    window has already closed.

    Triggered at the end of a sidecar push. For each (provider_id, account_id)
    pair covered by the payload, any row whose (window_type, variant, model_id)
    is not in the just-pushed set AND whose card_json carries a reset_at in the
    past is treated as a ghost — the source dropped the model from its model
    list (Antigravity rotates these regularly) and the prior window has expired.
    Returns the number of rows deleted.

    Scoped tightly to pairs in the batch so a partial collector cycle (one
    provider pushing a single card) never prunes another provider's healthy
    rows.
    """
    from app.models.db import LatestUsage

    if not batch_keys:
        return 0

    now = datetime.now(UTC)
    deleted = 0
    # First pass: walk each (pid, aid) and collect the row IDs to prune.
    # Doing the JSON parse / reset_at check in Python is unavoidable (the
    # reset_at lives inside the JSON blob), but the actual DELETE happens
    # in a single bulk statement per pair instead of N round trips.
    for (pid, aid), keys in batch_keys.items():
        try:
            rows = session.exec(
                select(LatestUsage).where(
                    LatestUsage.provider_id == pid,
                    LatestUsage.account_id == aid,
                )
            ).all()
            stale_ids: list[int] = []
            for row in rows:
                row_key = (row.window_type, row.variant, row.model_id)
                if row_key in keys:
                    continue
                try:
                    data = json.loads(row.card_json or "{}")
                except (ValueError, TypeError):
                    continue
                raw_reset = data.get("reset_at")
                if not raw_reset:
                    continue
                try:
                    reset_dt = parse_iso8601_utc(raw_reset)
                except (ValueError, AttributeError, TypeError):
                    continue
                if reset_dt >= now:
                    continue
                logger.info(
                    "Pruning ghost latest_usage row %s/%s %s/%s/%s (reset_at=%s in past)",
                    pid,
                    aid,
                    row.window_type,
                    row.variant,
                    row.model_id,
                    raw_reset,
                )
                if row.id is not None:
                    stale_ids.append(row.id)

            if stale_ids:
                session.exec(delete(LatestUsage).where(col(LatestUsage.id).in_(stale_ids)))
                deleted += len(stale_ids)
        except Exception as e:
            logger.warning("Stale-row prune failed for %s/%s: %s", pid, aid, e)
    return deleted


def evict_orphan_error_rows(session: Session) -> int:
    """One-shot cleanup: remove error rows that are superseded by healthy rows.

    Run once at startup so existing stale rows from before the suppression
    logic was added are removed without waiting for the next collect cycle.

    Multi-account hardened: a default-tagged error row is only evicted when
    a non-default healthy row already covers the SAME `(provider_id,
    window_type, variant, model_id)` slot. Pre-fix logic checked
    provider-level only and would silently kill a legitimate default-tagged
    error card at a slot no real-account row covers.
    Returns the number of rows deleted.
    """
    from app.models.db import LatestUsage

    deleted = 0
    try:
        all_rows = session.exec(select(LatestUsage)).all()
        # Index non-error rows by (provider_id, account_id) for same-account
        # eviction, and by full slot tuple for the default-orphan case. Only
        # default-tagged error rows whose slot already has a real-account
        # counterpart are eligible for default-orphan eviction.
        healthy_accounts: set[tuple[str, str]] = set()
        slot_has_real_account: set[tuple[str, str, str, str]] = set()
        for row in all_rows:
            if not is_error_card_json(row.card_json):
                healthy_accounts.add((row.provider_id, row.account_id))
                if row.account_id != "default":
                    slot_has_real_account.add(
                        (row.provider_id, row.window_type, row.variant, row.model_id)
                    )

        to_delete = []
        for row in all_rows:
            if not is_error_card_json(row.card_json):
                continue
            pid, aid = row.provider_id, row.account_id
            slot = (pid, row.window_type, row.variant, row.model_id)
            if (pid, aid) in healthy_accounts:
                # A healthy row for the same account supersedes this error row
                to_delete.append(row)
            elif aid == "default" and slot in slot_has_real_account:
                # A real-account row covers this slot — the default-tagged
                # error card is redundant and safe to drop.
                to_delete.append(row)

        for row in to_delete:
            try:
                with session.begin_nested():
                    session.delete(row)
                deleted += 1
            except Exception as e:
                logger.warning("evict_orphan_error_rows: delete failed: %s", e)

        if deleted:
            logger.info("evict_orphan_error_rows: removed %d stale error row(s)", deleted)
    except Exception as e:
        logger.warning("evict_orphan_error_rows failed: %s", e)
    return deleted
