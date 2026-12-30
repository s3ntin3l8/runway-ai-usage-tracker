"""Replace an account's sidecar-reported unified-Grok events with the cloud ledger's.

A capped first read schedules a backfill below the covered window, and a capped ongoing cycle
schedules the unread stretch inside it as a pending gap. When a step stores the cloud copy of
that stretch, the account's local `xai_cli` events from the unified login
(`credential_origin` scheme `file:`) in the stretch — bar the account's holes — are deleted in
the same transaction, so the same request is not counted twice. Direct xAI login events
(`path:`) and the cloud's own rows are never touched.
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import ColumnElement, and_, case, delete, not_, or_
from sqlmodel import Session, col

from app.core.source_apps import XAI_CLI
from app.models.db import UsageEvent
from app.services import xai_cloud_coverage as coverage_mod
from app.services.account_identity import canonical_account_id

PROVIDER_ID = coverage_mod.PROVIDER_ID
_HOLES_PER_CASE = 400


def _dt(ms: int) -> datetime:
    return datetime.fromtimestamp(ms / 1000, tz=UTC)


def _in_any_hole(holes: coverage_mod.Holes) -> ColumnElement[bool]:
    """``ts`` falls inside one of ``holes``."""
    terms = []
    for start, end in holes:
        after = col(UsageEvent.ts) > _dt(start)
        terms.append(and_(after, col(UsageEvent.ts) < _dt(end)) if end else after)
    return or_(
        *(
            case((or_(*terms[i : i + _HOLES_PER_CASE]), 1), else_=0) == 1
            for i in range(0, len(terms), _HOLES_PER_CASE)
        )
    )


def sidecar_cloud_where(
    account_id: str, from_ms: int, to_ms: int, holes: coverage_mod.Holes = ()
) -> list[ColumnElement[bool]]:
    """The exact rows a backfill replaces: this account's sidecar `xai_cli` events from the
    unified login in ``[from_ms, to_ms)``, bar ``holes``."""
    clauses: list[ColumnElement[bool]] = []
    if holes:
        clauses.append(not_(_in_any_hole(holes)))
    return clauses + [
        col(UsageEvent.provider_id) == PROVIDER_ID,
        col(UsageEvent.account_id) == canonical_account_id(account_id),
        col(UsageEvent.sidecar_id) != coverage_mod.CLOUD_SIDECAR_ID,
        col(UsageEvent.source_app) == XAI_CLI,
        col(UsageEvent.credential_origin).like("file:%"),
        col(UsageEvent.ts) >= _dt(from_ms),
        col(UsageEvent.ts) < _dt(to_ms),
    ]


def replace_sidecar_window(
    session: Session, account_id: str, from_ms: int, to_ms: int, holes: coverage_mod.Holes = ()
) -> tuple[int, set[tuple[str, str]]]:
    """Delete the account's unified-login sidecar rows in ``[from_ms, to_ms)``; the caller
    commits and rebuilds rollups. Returns the count and the ``(provider, account)`` pairs touched."""
    result = session.execute(
        delete(UsageEvent).where(*sidecar_cloud_where(account_id, from_ms, to_ms, holes))
    )
    deleted = int(getattr(result, "rowcount", 0) or 0)
    return deleted, ({(PROVIDER_ID, account_id)} if deleted else set())
