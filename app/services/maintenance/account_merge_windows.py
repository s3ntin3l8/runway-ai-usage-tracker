"""Closed windows after an account merge or un-merge.

Both move usage events between accounts, so the closed windows of either
account that overlap those events hold totals that no longer match.
"""

from __future__ import annotations

import logging
from datetime import datetime

from sqlalchemy import func
from sqlmodel import Session, col, select

from app.core.utils import scrub_log
from app.models.db import ProviderAccountMerge, UsageEvent
from app.services.account_identity import canonical_account_id
from app.services.account_merge_journal import MergeJournal
from app.services.maintenance.windows import rebuild_windows_overlapping

logger = logging.getLogger(__name__)

#: Ids per statement: well inside SQLite's limit on bound parameters.
_ID_CHUNK = 500


def usage_event_range(session: Session, event_ids: list[int]) -> tuple[datetime, datetime] | None:
    """The first and last timestamp of the named events, or None when there are none."""
    stamps: list[datetime] = []
    for start in range(0, len(event_ids), _ID_CHUNK):
        chunk = event_ids[start : start + _ID_CHUNK]
        bounds = session.exec(
            select(func.min(UsageEvent.ts), func.max(UsageEvent.ts)).where(
                col(UsageEvent.id).in_(chunk)
            )
        ).one()
        stamps.extend(stamp for stamp in bounds if stamp is not None)
    return (min(stamps), max(stamps)) if stamps else None


def merged_event_range(
    session: Session, provider_id: str, source_account_id: str
) -> tuple[datetime, datetime] | None:
    """:func:`usage_event_range` of the events one recorded merge moved."""
    record = session.exec(
        select(ProviderAccountMerge).where(
            ProviderAccountMerge.provider_id == provider_id,
            ProviderAccountMerge.source_account_id == canonical_account_id(source_account_id),
        )
    ).first()
    journal = MergeJournal.from_json(record.moved) if record else None
    return usage_event_range(session, journal.rows.get("usage_events", [])) if journal else None


def rebuild_merged_windows(
    session: Session,
    provider_id: str,
    account_ids: list[str],
    moved_range: tuple[datetime, datetime] | None,
) -> None:
    """Rebuild both accounts' closed windows over the moved events.

    Call it after the merge has committed: the rebuild commits per window. A
    failure is logged and swallowed, because the merge already happened and
    reporting it as failed would be wrong.
    """
    if moved_range is None:
        return
    try:
        rebuild_windows_overlapping(
            session,
            provider_id=provider_id,
            account_ids=account_ids,
            ts_min=moved_range[0],
            ts_max=moved_range[1],
        )
    except Exception:
        session.rollback()
        logger.exception(
            "Could not rebuild closed windows after an account merge change: %s/%s",
            scrub_log(provider_id),
            scrub_log(",".join(account_ids)),
        )
