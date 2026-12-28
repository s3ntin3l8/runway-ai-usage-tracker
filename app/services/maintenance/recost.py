"""Recompute usage_events.cost_usd (and derived rollups/windows) after a
provider_pricing seed change — the shared logic behind `scripts/recost_events.py`
and the Data Health `unpriced_models` and `stale_priced_models` fixes.

Three modes: the default full recost, `only_zero_cost` (give an unpriced model a
price) and `estimate_only` (refresh a stale computed estimate without touching
what the event displays unless it displays the estimate; see `_compute_changes`).

Cost resolution itself lives in `event_cost.resolve_event_cost`, the single
rule ingest and recost now share (see that module's docstring for the two
bugs unifying it fixed). This module adds the event-scanning, legacy
reported-cost derivation, and rollup/window rebuild orchestration around it.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import ColumnElement, and_, case, func, or_
from sqlmodel import Session, col, select

from app.models.db import ProviderConfig, UsageEvent
from app.services.cost_calculator import (
    PricingIndex,
    compute_event_cost_breakdown,
    is_aggregate_event_id,
    resolve_price_row,
)
from app.services.maintenance.event_cost import ResolvedCost, resolve_event_cost
from app.services.maintenance.rebuild import rebuild_pairs_best_effort
from app.services.maintenance.retry import (
    DEFAULT_LOCK_PROFILE,
    LockRetryProfile,
    commit_batch,
)
from app.services.maintenance.windows import rebuild_windows_for_providers
from app.services.model_normalization import is_free_tier_model_id
from app.services.period_rollups import rebuild_rollups_for_pairs

_EVENT_BATCH = 1000

#: What the batch write is called in the retry log — never the SQL or the
#: bound parameters.
_BATCH_ACTION = "recost batch update of UsageEvent"


def is_priced_on_purpose_free(provider_id: str, model_id: str) -> bool:
    """Free routes, free-tier ids and the sentinels are priced at $0 on purpose,
    not missing a rate: Data Health never lists them and `estimate_only` never
    refreshes them (a free id can still resolve a seeded exact row)."""
    if provider_id == "opencode-free":
        return True
    m = model_id.lower()
    return is_free_tier_model_id(m) or m in ("unknown", "")


@dataclass(frozen=True)
class _RecostEvent:
    """Only the scalar columns needed for pricing, without ORM/raw payloads."""

    id: int
    provider_id: str
    account_id: str
    event_id: str
    ts: datetime
    model_id: str | None
    tokens_input: int
    tokens_output: int
    tokens_cache_read: int
    tokens_cache_create: int
    tokens_reasoning: int
    tokens_cache_create_1h: int
    tokens_cache_create_5m: int
    cost_usd: float
    cost_reported_usd: float | None
    cost_estimated_usd: float
    speed: str | None
    service_tier: str | None


@dataclass(frozen=True)
class RecostChange:
    event_id: int
    provider_id: str
    account_id: str
    event_ref: str  # event_id column, for display
    old_cost_usd: float
    resolved: ResolvedCost
    # Only meaningful in estimate_only mode.
    old_cost_estimated_usd: float = 0.0
    cost_usd_kept: bool = False


@dataclass
class RecostPlan:
    updated: int = 0
    unchanged: int = 0
    zeroed: int = 0
    skipped_still_unpriced: int = 0
    # estimate_only: events with no stored estimate (legacy rows); left alone.
    skipped_unpopulated: int = 0
    affected_pairs: set[tuple[str, str]] = field(default_factory=set)
    samples: list[RecostChange] = field(default_factory=list)
    # estimate_only bookkeeping: stored vs recomputed estimate over the events
    # that change, and how many keep their cost_usd (it shows a reported cost
    # or a billing-type choice rather than the estimate).
    stored_estimate_sum: float = 0.0
    new_estimate_sum: float = 0.0
    kept_cost_usd: int = 0


@dataclass
class RecostResult(RecostPlan):
    rollups_rebuilt_pairs: int = 0
    windows_rebuilt: int = 0


def _event_scope(
    providers: list[str] | None,
    since: date | None,
    only_zero_cost: bool,
    estimate_only: bool = False,
    models: list[str] | None = None,
):
    columns = [getattr(UsageEvent, name) for name in _RecostEvent.__dataclass_fields__]
    stmt = select(*columns).where(UsageEvent.kind == "message")
    if providers:
        stmt = stmt.where(UsageEvent.provider_id.in_(providers))  # type: ignore[attr-defined]
    if since:
        stmt = stmt.where(UsageEvent.ts >= datetime(since.year, since.month, since.day, tzinfo=UTC))
    if only_zero_cost:
        stmt = stmt.where(UsageEvent.cost_usd == 0.0)
    if estimate_only:
        # $0 events belong to `unpriced_models`; this mode only refreshes
        # events that already carry a cost.
        stmt = stmt.where(UsageEvent.cost_usd != 0.0)
    if models is not None:
        stmt = stmt.where(UsageEvent.model_id.in_(models))  # type: ignore[union-attr]
    return stmt.order_by(col(UsageEvent.ts), col(UsageEvent.id))


def _event_pages(
    session: Session,
    providers: list[str] | None,
    since: date | None,
    only_zero_cost: bool,
    estimate_only: bool = False,
    models: list[str] | None = None,
) -> Iterator[_RecostEvent]:
    # No live cursor across the caller's periodic commits. Keyset pagination
    # also survives cost changes that remove rows from the only-zero filter;
    # OFFSET would skip events. Ignore events inserted after the scan starts.
    max_id = session.execute(select(func.max(UsageEvent.id))).scalar_one()
    if max_id is None:
        return
    scope = _event_scope(providers, since, only_zero_cost, estimate_only, models).where(
        col(UsageEvent.id) <= max_id
    )
    cursor: tuple[datetime, int] | None = None
    while True:
        stmt = scope
        if cursor is not None:
            ts, row_id = cursor
            stmt = stmt.where(
                # SQLite cannot infer that the two separately bound timestamp
                # operands in OR are equal. Supply the range explicitly so
                # (kind, ts) / (provider, account, ts) indexes seek past old pages.
                col(UsageEvent.ts) >= ts,
                or_(
                    col(UsageEvent.ts) > ts,
                    (col(UsageEvent.ts) == ts) & (col(UsageEvent.id) > row_id),
                ),
            )
        rows = session.execute(stmt.limit(_EVENT_BATCH)).all()
        if not rows:
            return
        for values in rows:
            ev = _RecostEvent(*values)
            cursor = (ev.ts, ev.id)
            yield ev


def legacy_reported_cost(
    cost_reported_usd: float | None,
    provider_id: str,
    cost_usd: float,
    cost_estimated_usd: float,
) -> float | None:
    """What `reported_cost` should be for an event that may predate the
    `cost_reported_usd` column: OpenCode's legacy backends logged their
    subscription amount straight into `cost_usd`, so an event with no
    `cost_reported_usd` yet gets that value read back as its report.

    Only a positive `cost_usd` with no stored estimate is such a row: an event
    sent without a cost holds $0 or our own estimate, neither of which is a
    report. `legacy_reported_cost_sql` is the SQL twin."""
    if cost_reported_usd is not None:
        return cost_reported_usd
    if provider_id.startswith("opencode") and cost_usd > 0 and cost_estimated_usd == 0:
        return cost_usd
    return None


def _legacy_reported_cost(ev: _RecostEvent) -> float | None:
    return legacy_reported_cost(
        ev.cost_reported_usd, ev.provider_id, ev.cost_usd, ev.cost_estimated_usd
    )


def legacy_reported_cost_sql() -> ColumnElement[float]:
    """`cost_reported_usd` for a bulk retag off an OpenCode provider id, which
    must store the report before `legacy_reported_cost` stops recognizing the
    row. The caller's WHERE clause is what limits it to OpenCode rows."""
    is_legacy_report = and_(col(UsageEvent.cost_usd) > 0, col(UsageEvent.cost_estimated_usd) == 0)
    return func.coalesce(
        UsageEvent.cost_reported_usd, case((is_legacy_report, UsageEvent.cost_usd))
    )


@dataclass(frozen=True)
class RecostSkip:
    reason: str  # "unchanged" | "still_unpriced" | "unpopulated"


def _compute_changes(
    session: Session,
    providers: list[str] | None,
    since: date | None,
    only_zero_cost: bool,
    estimate_only: bool = False,
    models: list[str] | None = None,
) -> Iterator[RecostChange | RecostSkip]:
    """Yields a RecostChange per event that needs a write, or a skip-reason
    string for one that doesn't — callers that only need the changes can
    filter with `isinstance(x, RecostChange)`; plan_recost also tallies the
    skip reasons for an accurate preview count.

    `estimate_only` is the Data Health `stale_priced_models` rule: an event is a
    candidate only when the estimate from today's price table at its own `ts`
    differs from the stored `cost_estimated_usd`. A candidate gets a new
    estimate and cost breakdown; `cost_usd` follows only when it currently
    equals the old estimate (the event displays the estimate); `cost_reported_usd`
    is never touched. So a reported cost or a `billing_type` change since
    ingest never alters history, and a real price change stays safe because
    `resolve_price_row` picks the row in effect at the event's own date."""
    configs = {
        (c.provider_id, c.account_id): c.billing_type
        for c in session.exec(select(ProviderConfig)).all()
    }
    pricing_index = PricingIndex.load(session, providers)
    for ev in _event_pages(session, providers, since, only_zero_cost, estimate_only, models):
        billing_type = configs.get((ev.provider_id, ev.account_id), "unknown")
        price_row = resolve_price_row(
            session, ev.provider_id, ev.model_id, ev.ts, index=pricing_index
        )
        if estimate_only:
            if ev.cost_estimated_usd <= 0:
                # Legacy row whose estimate was never populated: nothing to
                # call stale, and rewriting it would change history.
                yield RecostSkip("unpopulated")
                continue
            if price_row is None or is_priced_on_purpose_free(ev.provider_id, ev.model_id or ""):
                # No rate resolves (nothing to refresh the estimate from) or the
                # event is free on purpose.
                yield RecostSkip("unchanged")
                continue
            # Not `resolve_event_cost`: its cost_usd selection (reported vs
            # estimate by billing_type) is exactly what this mode must not
            # redo; only the computed estimate and its breakdown are wanted.
            breakdown = compute_event_cost_breakdown(
                session,
                provider_id=ev.provider_id,
                model_id=ev.model_id,
                ts=ev.ts,
                tokens_input=ev.tokens_input,
                tokens_output=ev.tokens_output,
                tokens_cache_read=ev.tokens_cache_read,
                tokens_cache_create=ev.tokens_cache_create,
                tokens_reasoning=ev.tokens_reasoning,
                tokens_cache_create_1h=ev.tokens_cache_create_1h,
                tokens_cache_create_5m=ev.tokens_cache_create_5m,
                standard_tier_only=is_aggregate_event_id(ev.event_id),
                speed=ev.speed,
                service_tier=ev.service_tier,
                _resolved_price_row=price_row,
                _price_row_resolved=True,
            )
            if abs(breakdown.total - ev.cost_estimated_usd) <= 1e-9:
                yield RecostSkip("unchanged")
                continue
            shows_estimate = abs(ev.cost_usd - ev.cost_estimated_usd) <= 1e-9
            yield RecostChange(
                event_id=ev.id,
                provider_id=ev.provider_id,
                account_id=ev.account_id,
                event_ref=ev.event_id,
                old_cost_usd=ev.cost_usd,
                resolved=ResolvedCost(
                    cost_usd=breakdown.total if shows_estimate else ev.cost_usd,
                    cost_reported_usd=ev.cost_reported_usd,
                    cost_estimated_usd=breakdown.total,
                    breakdown=breakdown,
                ),
                old_cost_estimated_usd=ev.cost_estimated_usd,
                cost_usd_kept=not shows_estimate,
            )
            continue
        resolved = resolve_event_cost(
            session,
            provider_id=ev.provider_id,
            model_id=ev.model_id,
            ts=ev.ts,
            tokens_input=ev.tokens_input,
            tokens_output=ev.tokens_output,
            tokens_cache_read=ev.tokens_cache_read,
            tokens_cache_create=ev.tokens_cache_create,
            tokens_reasoning=ev.tokens_reasoning,
            tokens_cache_create_1h=ev.tokens_cache_create_1h,
            tokens_cache_create_5m=ev.tokens_cache_create_5m,
            billing_type=billing_type,
            reported_cost=_legacy_reported_cost(ev),
            standard_tier_only=is_aggregate_event_id(ev.event_id),
            speed=ev.speed,
            service_tier=ev.service_tier,
            resolved_price_row=price_row,
            price_row_resolved=True,
        )
        if only_zero_cost and resolved.cost_usd <= ev.cost_usd:
            # only_zero_cost is the Data Health "give an unpriced model a
            # price" fixer's contract: it never lowers an existing cost, and
            # skips a row that's still zero after resolving (still unpriced).
            yield RecostSkip("still_unpriced")
            continue
        changed = (
            abs(resolved.cost_usd - ev.cost_usd) > 1e-9
            or abs(resolved.cost_estimated_usd - ev.cost_estimated_usd) > 1e-9
            or resolved.cost_reported_usd != ev.cost_reported_usd
        )
        if not changed:
            yield RecostSkip("unchanged")
            continue
        yield RecostChange(
            event_id=ev.id,
            provider_id=ev.provider_id,
            account_id=ev.account_id,
            event_ref=ev.event_id,
            old_cost_usd=ev.cost_usd,
            resolved=resolved,
        )


def _check_modes(only_zero_cost: bool, estimate_only: bool) -> None:
    if only_zero_cost and estimate_only:
        raise ValueError("only_zero_cost and estimate_only are mutually exclusive")


def plan_recost(
    session: Session,
    providers: list[str] | None,
    *,
    since: date | None = None,
    only_zero_cost: bool = False,
    estimate_only: bool = False,
    models: list[str] | None = None,
    sample_size: int = 20,
) -> RecostPlan:
    """Read-only preview — no writes, no commit."""
    _check_modes(only_zero_cost, estimate_only)
    plan = RecostPlan()
    for item in _compute_changes(session, providers, since, only_zero_cost, estimate_only, models):
        if isinstance(item, RecostSkip):
            if item.reason == "unchanged":
                plan.unchanged += 1
            else:
                plan.skipped_unpopulated += item.reason == "unpopulated"
                plan.skipped_still_unpriced += item.reason == "still_unpriced"
            continue
        plan.affected_pairs.add((item.provider_id, item.account_id))
        if estimate_only:
            plan.stored_estimate_sum += item.old_cost_estimated_usd
            plan.new_estimate_sum += item.resolved.cost_estimated_usd
            plan.kept_cost_usd += int(item.cost_usd_kept)
        if item.resolved.cost_usd == 0.0:
            plan.zeroed += 1
        else:
            plan.updated += 1
        if len(plan.samples) < sample_size:
            plan.samples.append(item)
    return plan


def apply_recost(
    session: Session,
    providers: list[str] | None,
    *,
    since: date | None = None,
    only_zero_cost: bool = False,
    estimate_only: bool = False,
    models: list[str] | None = None,
    skip_rollups: bool = False,
    skip_windows: bool = False,
    lock_profile: LockRetryProfile = DEFAULT_LOCK_PROFILE,
) -> RecostResult:
    """Recompute cost_usd for events in scope, then rebuild the rollups and
    windows for every affected (provider_id, account_id) pair. Commits as it
    goes (batched every 1000 events, matching the prior script's behavior).

    Each batch is retried when the database is locked (`lock_profile` — the
    Data Health checks pass a longer one, since they run against a live
    server). A run that dies half-way still rebuilds the derived tables of the
    batches it did commit, so they do not lag until the next successful run.
    """
    _check_modes(only_zero_cost, estimate_only)
    result = RecostResult()
    writes: list[dict[str, Any]] = []
    # The pairs of the batch being written, and of every batch already
    # committed — the latter is what a failed run rebuilds.
    batch_pairs: set[tuple[str, str]] = set()
    committed_pairs: set[tuple[str, str]] = set()
    batches_done = False
    try:
        for item in _compute_changes(
            session, providers, since, only_zero_cost, estimate_only, models
        ):
            if isinstance(item, RecostSkip):
                if item.reason == "unchanged":
                    result.unchanged += 1
                else:
                    result.skipped_unpopulated += item.reason == "unpopulated"
                    result.skipped_still_unpriced += item.reason == "still_unpriced"
                continue
            writes.append(
                {
                    "id": item.event_id,
                    "cost_usd": item.resolved.cost_usd,
                    "cost_reported_usd": item.resolved.cost_reported_usd,
                    "cost_estimated_usd": item.resolved.cost_estimated_usd,
                    "cost_input": item.resolved.breakdown.input,
                    "cost_output": item.resolved.breakdown.output,
                    "cost_cache_read": item.resolved.breakdown.cache_read,
                    "cost_cache_create": item.resolved.breakdown.cache_create,
                }
            )
            batch_pairs.add((item.provider_id, item.account_id))
            result.affected_pairs.add((item.provider_id, item.account_id))
            if item.resolved.cost_usd == 0.0:
                result.zeroed += 1
            else:
                result.updated += 1
            if len(writes) == _EVENT_BATCH:
                commit_batch(
                    session,
                    UsageEvent,
                    writes,
                    action_desc=_BATCH_ACTION,
                    profile=lock_profile,
                )
                committed_pairs |= batch_pairs
                writes.clear()
                batch_pairs.clear()
        if writes:
            commit_batch(
                session,
                UsageEvent,
                writes,
                action_desc=_BATCH_ACTION,
                profile=lock_profile,
            )
            committed_pairs |= batch_pairs
            writes.clear()
            batch_pairs.clear()
        else:
            # Nothing left to write — end the read transaction, as the
            # single-commit path this replaced did.
            session.commit()
        batches_done = True

        if not skip_rollups and result.affected_pairs:
            rebuild_rollups_for_pairs(session, result.affected_pairs)
            session.commit()
            result.rollups_rebuilt_pairs = len(result.affected_pairs)

        if not skip_windows and result.affected_pairs:
            touched_providers = sorted({p for p, _a in result.affected_pairs})
            result.windows_rebuilt = rebuild_windows_for_providers(session, touched_providers)
    finally:
        if not batches_done:
            # The run died before it could rebuild the derived tables. Rebuild
            # the pairs it did commit, best effort: the original failure is
            # what the caller must see.
            rebuild_pairs_best_effort(session, committed_pairs, action_desc="recost")

    return result
