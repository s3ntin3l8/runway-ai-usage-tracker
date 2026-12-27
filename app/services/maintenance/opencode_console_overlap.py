"""Replace an account's sidecar-reported OpenCode history with the console's request log — the
Data Health ``opencode_console_overlap`` fixer.

The console collector owns a request only from a restart point on (see
``app/services/opencode_console_events.py``): an account that already held sidecar events when it
first read the console starts from now, because the console's 30-day log overlaps those events
under other ids. The older history stays as the sidecar stored it, and for a pooled key it is
mis-attributed (before #1564 every Hermes event was stamped on the one account the host reported).
Rows cannot be matched one by one (Hermes reports per-session usage deltas, not per request), so the
repair replaces by window and account.

``apply`` only *schedules* it: it sets ``OpenCodeConsoleState.backfill_from_ms``. The collector's
following good cycles read the log below ``covered_since_ms`` back to that point, one page-capped step
each, and in the transaction that stores a step's console copy delete the sidecar rows of the stretch
it covered (see ``replace_sidecar_window``). A failing step deletes nothing and keeps the flag.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import ColumnElement, and_, case, delete, func, not_, or_
from sqlmodel import Session, col, select

from app.models.db import CredentialSource, OpenCodeConsoleState, ProviderConfig, UsageEvent
from app.services import opencode_console_coverage as coverage_mod
from app.services.account_identity import canonical_account_id

PROVIDER_ID = coverage_mod.PROVIDER_ID
RETENTION_MS = 30 * 24 * 3600 * 1000
_HOLES_PER_CASE = 400


@dataclass
class OverlapPlan:
    account_id: str = ""
    events: int = 0
    tokens: int = 0
    cost_usd: float = 0.0
    backfill_from_ms: int = 0
    covered_since_ms: int = 0
    pending: bool = False  # a backfill is already scheduled for this account


@dataclass
class OverlapResult:
    account_id: str = ""
    backfill_from_ms: int = 0
    scheduled: bool = False


def _ms(ts: datetime) -> int:
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=UTC)
    return int(ts.timestamp() * 1000)


def _dt(ms: int) -> datetime:
    return datetime.fromtimestamp(ms / 1000, tz=UTC)


def _in_any_hole(holes: coverage_mod.Holes) -> ColumnElement[bool]:
    """``ts`` falls inside one of ``holes``."""
    terms = []
    for start, end in holes:
        # ``end == 0`` is a hole that has not recovered: open-ended.
        after = col(UsageEvent.ts) > _dt(start)
        terms.append(and_(after, col(UsageEvent.ts) < _dt(end)) if end else after)
    # A flat chain of a thousand terms is more than SQLite's expression depth allows, and
    # SQLAlchemy flattens nested ``or_``; a ``CASE`` per chunk keeps each chain short.
    return or_(
        *(
            case((or_(*terms[i : i + _HOLES_PER_CASE]), 1), else_=0) == 1
            for i in range(0, len(terms), _HOLES_PER_CASE)
        )
    )


def sidecar_go_where(
    account_id: str, from_ms: int, to_ms: int, holes: coverage_mod.Holes = ()
) -> list[ColumnElement[bool]]:
    """The exact rows a backfill replaces: this account's sidecar-reported Go-tier ``opencode``
    events in ``[from_ms, to_ms)``, bar the account's ``holes`` (stretches the console skipped on
    purpose, whose sidecar rows stay). Never the console's own rows, Zen rows or another account."""
    clauses: list[ColumnElement[bool]] = []
    if holes:
        clauses.append(not_(_in_any_hole(holes)))
    return clauses + [
        col(UsageEvent.provider_id) == PROVIDER_ID,
        col(UsageEvent.account_id) == account_id,
        col(UsageEvent.sidecar_id) != coverage_mod.CONSOLE_SIDECAR_ID,
        or_(
            col(UsageEvent.raw_provider_id).is_(None),
            col(UsageEvent.raw_provider_id) == "opencode-go",
        ),
        col(UsageEvent.ts) >= _dt(from_ms),
        col(UsageEvent.ts) < _dt(to_ms),
    ]


def enabled_accounts(session: Session) -> set[str]:
    """OpenCode accounts the collector manager reads: an enabled, non-archived config, or a
    sidecar-discovered credential source that is enabled (the set ``console_coverage`` treats as
    known)."""
    configured = session.exec(
        select(ProviderConfig.account_id).where(
            ProviderConfig.provider_id == PROVIDER_ID,
            ProviderConfig.enabled == True,  # noqa: E712 — SQLModel needs the ==
            ProviderConfig.archived == False,  # noqa: E712
        )
    ).all()
    discovered = session.exec(
        select(CredentialSource.account_id).where(
            CredentialSource.provider_id == PROVIDER_ID,
            CredentialSource.enabled == True,  # noqa: E712
        )
    ).all()
    return {canonical_account_id(account_id) for account_id in (*configured, *discovered)}


def plan_for_state(
    session: Session, state: OpenCodeConsoleState, *, now_ms: int | None = None
) -> OverlapPlan | None:
    """What the backfill of one account would replace; ``None`` when there is nothing to do."""
    now_ms = int(time.time() * 1000) if now_ms is None else now_ms
    if state.last_outcome not in coverage_mod.GOOD_OUTCOMES or not state.covered_since_ms:
        return None
    if canonical_account_id(state.account_id) not in enabled_accounts(session):
        return None  # no collector reads it, so a scheduled backfill would never run
    floor = now_ms - RETENTION_MS
    if state.covered_since_ms <= floor:
        return None  # the console already covers the whole retention
    where = sidecar_go_where(
        state.account_id, floor, state.covered_since_ms, coverage_mod.holes_of(state)
    )
    events, tokens, cost, oldest = session.execute(
        select(
            func.count(),
            func.coalesce(
                func.sum(
                    func.coalesce(UsageEvent.tokens_input, 0)
                    + func.coalesce(UsageEvent.tokens_output, 0)
                    + func.coalesce(UsageEvent.tokens_cache_read, 0)
                    + func.coalesce(UsageEvent.tokens_cache_create, 0)
                    + func.coalesce(UsageEvent.tokens_reasoning, 0)
                ),
                0,
            ),
            func.coalesce(func.sum(func.coalesce(UsageEvent.cost_usd, 0.0)), 0.0),
            func.min(UsageEvent.ts),
        ).where(*where)
    ).one()
    if not events:
        return None
    return OverlapPlan(
        account_id=state.account_id,
        events=int(events),
        tokens=int(tokens),
        cost_usd=float(cost),
        # The oldest row it replaces (the log keeps 30 days; older rows stay as stored).
        backfill_from_ms=max(floor, _ms(oldest)),
        covered_since_ms=state.covered_since_ms,
        pending=bool(state.backfill_from_ms),
    )


def plan_opencode_console_overlap(
    session: Session, *, now_ms: int | None = None
) -> list[OverlapPlan]:
    """Read-only preview: one entry per account that has sidecar history the console can replace."""
    plans = []
    for state in session.exec(
        select(OpenCodeConsoleState).order_by(OpenCodeConsoleState.account_id)
    ):
        plan = plan_for_state(session, state, now_ms=now_ms)
        if plan:
            plans.append(plan)
    return plans


def apply_opencode_console_overlap(
    session: Session, account_id: str, *, now_ms: int | None = None
) -> OverlapResult:
    """Schedule the backfill for one account: set the flag, delete nothing. Idempotent."""
    state = session.get(OpenCodeConsoleState, account_id)
    plan = plan_for_state(session, state, now_ms=now_ms) if state else None
    if state is None or plan is None:
        return OverlapResult(account_id=account_id)
    state.backfill_from_ms = plan.backfill_from_ms
    session.add(state)
    session.commit()
    return OverlapResult(
        account_id=account_id, backfill_from_ms=plan.backfill_from_ms, scheduled=True
    )


def replace_sidecar_window(
    session: Session, account_id: str, from_ms: int, to_ms: int, holes: coverage_mod.Holes = ()
) -> tuple[int, set[tuple[str, str]]]:
    """Delete the account's sidecar Go-tier rows in ``[from_ms, to_ms)``; the caller commits and
    rebuilds rollups. Returns the count and the ``(provider, account)`` pairs touched."""
    result = session.execute(
        delete(UsageEvent).where(*sidecar_go_where(account_id, from_ms, to_ms, holes))
    )
    deleted = int(getattr(result, "rowcount", 0) or 0)
    return deleted, ({(PROVIDER_ID, account_id)} if deleted else set())
