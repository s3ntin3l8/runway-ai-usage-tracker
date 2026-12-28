"""Lower ``tokens_output`` of stored events that count reasoning tokens twice.

Codex, Hermes and MiniMax Code report reasoning *inside* their output count. Their
extractors used to store that count unchanged, and the server prices reasoning on top of
output, so those tokens were billed twice. Fixed extractors send disjoint buckets; this
repair does the same to the events stored before.

The OpenCode console log counts the same way. Its events (id prefix ``opencode-console|``)
are written by the server, which marks them ``SPLIT`` since it subtracts, so every unmarked
one is raw, whatever its client or ingest time. One with more reasoning than output cannot
be inclusive and is left alone, as the ingest does.

Which rows are lowered is decided by ``usage_events.reasoning_split``, never by the counts
(raw and corrected counts can look alike):

- ``SPLIT``: already disjoint (a fixed sidecar, or this repair). Never touched.
- ``RAW``: provably sent by a sidecar that keeps reasoning inside output. Lowered.
- ``REBUILD_PENDING``: lowered by this repair, rollups and windows not yet rebuilt.
- ``NULL``: except for console events, stored without proof either way. Raw only if
  ingested before ``FIX_EPOCH``,
  when no sidecar could split yet; otherwise left alone, because a source or edge build
  may already have split it.

A run lowers and reprices one batch per transaction and marks it ``REBUILD_PENDING``;
rollups and closed windows are rebuilt afterwards. An interrupted run is finished by
running it again.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import ColumnElement, and_, func, or_, update
from sqlmodel import Session, col, select

from app.core.source_apps import CODEX, HERMES, MINIMAX_CODE
from app.models.db import ProviderConfig, UsageEvent
from app.services.cost_calculator import is_aggregate_event_id
from app.services.maintenance.event_cost import resolve_event_cost
from app.services.maintenance.recost import legacy_reported_cost
from app.services.maintenance.retry import (
    DEFAULT_LOCK_PROFILE,
    LockRetryProfile,
    retry_on_lock,
)
from app.services.maintenance.windows import rebuild_windows_overlapping
from app.services.opencode_console_coverage import EVENT_ID_PREFIX as _CONSOLE_PREFIX
from app.services.period_rollups import rebuild_rollups_for_pairs

logger = logging.getLogger(__name__)

RAW = 0
SPLIT = 1
REBUILD_PENDING = 2

# The commit that made the extractors split (9dfb61c7). Nothing ingested earlier is split.
FIX_EPOCH = datetime(2026, 12, 27, 4, 7, tzinfo=UTC)
# The last release whose sidecar keeps reasoning inside output.
_LAST_RAW_RELEASE = (3, 3, 2)
# A plain release only: edge, beta and source builds carry a suffix and can be either.
_PLAIN_RELEASE = re.compile(r"v?(\d+)\.(\d+)\.(\d+)")

_BATCH = 500


def is_raw_release(sidecar_version: str | None) -> bool:
    """Whether a sidecar of this version certainly sends reasoning inside output."""
    match = _PLAIN_RELEASE.fullmatch(sidecar_version or "")
    return match is not None and tuple(int(part) for part in match.groups()) <= _LAST_RAW_RELEASE


def _affected_producer() -> ColumnElement[bool]:
    """Events of a client whose log counts reasoning inside output.

    By client, not provider: OpenCode files disjoint events under ``chatgpt`` too, and
    Hermes files under whichever provider it called. The id shapes cover rows stored
    before ``source_app`` named the client.
    """
    return or_(
        col(UsageEvent.source_app).in_((CODEX, HERMES, MINIMAX_CODE)),
        and_(
            col(UsageEvent.provider_id) == "chatgpt",
            col(UsageEvent.event_id).like("%|line!_%", escape="!"),
        ),
        col(UsageEvent.event_id).like("hermes|%"),
    )


def _console_event() -> ColumnElement[bool]:
    return col(UsageEvent.event_id).startswith(_CONSOLE_PREFIX, autoescape=True)


def raw_where() -> list[ColumnElement[bool]]:
    """Stored events whose output still includes their reasoning."""
    return [
        col(UsageEvent.kind) == "message",
        col(UsageEvent.tokens_reasoning) > 0,
        or_(
            and_(
                _console_event(),
                col(UsageEvent.reasoning_split).is_(None),
                col(UsageEvent.tokens_reasoning) <= col(UsageEvent.tokens_output),
            ),
            and_(
                ~_console_event(),
                _affected_producer(),
                or_(
                    col(UsageEvent.reasoning_split) == RAW,
                    and_(
                        col(UsageEvent.reasoning_split).is_(None),
                        col(UsageEvent.ingested_at) < FIX_EPOCH,
                    ),
                ),
            ),
        ),
    ]


@dataclass
class ReasoningPlan:
    events: int = 0
    # Lowered by an interrupted run whose rebuild is still owed.
    pending_rebuild: int = 0
    # Stored without proof either way, so left alone.
    unproven: int = 0
    tokens: int = 0
    cost_usd: float = 0.0
    accounts: list[str] = field(default_factory=list)
    samples: list[str] = field(default_factory=list)

    @property
    def work(self) -> int:
        return self.events + self.pending_rebuild


@dataclass
class ReasoningResult:
    events_updated: int = 0
    rollup_pairs_rebuilt: int = 0
    windows_rebuilt: int = 0


def plan_reasoning_double_count(session: Session, *, sample_size: int = 5) -> ReasoningPlan:
    """What would be repaired. Read-only."""
    where = raw_where()
    events, tokens, cost = session.exec(
        select(
            func.count(),
            # What the repair removes: the reasoning, clamped to the stored output.
            func.coalesce(
                func.sum(func.min(UsageEvent.tokens_output, UsageEvent.tokens_reasoning)), 0
            ),
            func.coalesce(func.sum(UsageEvent.cost_usd), 0.0),
        ).where(*where)
    ).one()
    plan = ReasoningPlan(events=int(events), tokens=int(tokens), cost_usd=float(cost))
    plan.pending_rebuild = session.exec(
        select(func.count()).where(col(UsageEvent.reasoning_split) == REBUILD_PENDING)
    ).one()
    plan.unproven = session.exec(
        select(func.count()).where(
            col(UsageEvent.kind) == "message",
            col(UsageEvent.tokens_reasoning) > 0,
            _affected_producer(),
            ~_console_event(),
            col(UsageEvent.reasoning_split).is_(None),
            col(UsageEvent.ingested_at) >= FIX_EPOCH,
        )
    ).one()
    if plan.events:
        plan.accounts = sorted(
            session.exec(select(UsageEvent.account_id).where(*where).distinct()).all()
        )
        plan.samples = list(
            session.exec(
                select(UsageEvent.event_id)
                .where(*where)
                .order_by(col(UsageEvent.id))
                .limit(sample_size)
            )
        )
    return plan


def _lower_batch(session: Session, ids: Sequence[int], billing: dict[tuple[str, str], str]) -> int:
    """Lower and reprice one batch in one transaction.

    The update comes first and repeats ``raw_where``: it takes the write lock before
    anything is read, and a row that ingest replaced since the ids were listed is skipped.
    """
    updated = list(
        session.execute(
            update(UsageEvent)
            .where(col(UsageEvent.id).in_(ids), *raw_where())
            .values(
                tokens_output=func.max(UsageEvent.tokens_output - UsageEvent.tokens_reasoning, 0),
                reasoning_split=REBUILD_PENDING,
            )
            .returning(col(UsageEvent.id))
            .execution_options(synchronize_session=False)
        ).scalars()
    )
    if not updated:
        session.commit()
        return 0
    writes: list[dict[str, Any]] = []
    for ev in session.exec(select(UsageEvent).where(col(UsageEvent.id).in_(updated))):
        # A row from before the cost columns holds its reported amount in cost_usd.
        reported = legacy_reported_cost(
            ev.cost_reported_usd, ev.provider_id, ev.cost_usd, ev.cost_estimated_usd
        )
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
            billing_type=billing.get((ev.provider_id, ev.account_id), "unknown"),
            reported_cost=reported,
            standard_tier_only=is_aggregate_event_id(ev.event_id),
            speed=ev.speed,
            service_tier=ev.service_tier,
        )
        writes.append(
            {
                "id": ev.id,
                "cost_usd": resolved.cost_usd,
                "cost_reported_usd": resolved.cost_reported_usd,
                "cost_estimated_usd": resolved.cost_estimated_usd,
                "cost_input": resolved.breakdown.input,
                "cost_output": resolved.breakdown.output,
                "cost_cache_read": resolved.breakdown.cache_read,
                "cost_cache_create": resolved.breakdown.cache_create,
            }
        )
    session.execute(update(UsageEvent), writes)
    session.commit()
    session.expunge_all()
    return len(updated)


def _rebuild_pending(session: Session, result: ReasoningResult, profile: LockRetryProfile) -> None:
    """Rebuild what derives from the lowered rows, then mark them ``SPLIT``."""
    rows = session.exec(
        select(UsageEvent.id, UsageEvent.provider_id, UsageEvent.account_id, UsageEvent.ts).where(
            col(UsageEvent.reasoning_split) == REBUILD_PENDING
        )
    ).all()
    session.commit()  # end the read transaction before writing
    if not rows:
        return
    pairs = {(provider, account) for _, provider, account, _ in rows}

    def _rollups() -> None:
        rebuild_rollups_for_pairs(session, pairs)
        session.commit()

    retry_on_lock(
        _rollups,
        session=session,
        action_desc="reasoning repair rollup rebuild",
        max_retries=profile.max_retries,
        initial_backoff=profile.initial_backoff,
    )
    result.rollup_pairs_rebuilt = len(pairs)
    for provider in sorted({p for p, _a in pairs}):
        stamps = [ts for _, p, _, ts in rows if p == provider]
        result.windows_rebuilt += rebuild_windows_overlapping(
            session,
            provider_id=provider,
            account_ids=sorted({a for p, a in pairs if p == provider}),
            ts_min=min(stamps),
            ts_max=max(stamps),
            max_retries=profile.max_retries,
            initial_backoff=profile.initial_backoff,
        )
    ids = [int(row_id) for row_id, *_ in rows if row_id is not None]

    def _done() -> None:
        for start in range(0, len(ids), _BATCH):
            session.execute(
                update(UsageEvent)
                .where(
                    col(UsageEvent.id).in_(ids[start : start + _BATCH]),
                    col(UsageEvent.reasoning_split) == REBUILD_PENDING,
                )
                .values(reasoning_split=SPLIT)
                .execution_options(synchronize_session=False)
            )
        session.commit()

    retry_on_lock(
        _done,
        session=session,
        action_desc="reasoning repair completion mark",
        max_retries=profile.max_retries,
        initial_backoff=profile.initial_backoff,
    )


def apply_reasoning_double_count(
    session: Session,
    *,
    batch_size: int = _BATCH,
    lock_profile: LockRetryProfile = DEFAULT_LOCK_PROFILE,
) -> ReasoningResult:
    """Lower the raw events, then rebuild the affected rollups and closed windows.

    Commits per batch. A run that fails still rebuilds the batches it committed (best
    effort); whatever stays unbuilt keeps its ``REBUILD_PENDING`` mark for the next run.
    """
    result = ReasoningResult()
    ids = [
        int(row_id)
        for row_id in session.exec(
            select(UsageEvent.id).where(*raw_where()).order_by(col(UsageEvent.id))
        )
        if row_id is not None
    ]
    billing = {
        (c.provider_id, c.account_id): c.billing_type
        for c in session.exec(select(ProviderConfig)).all()
    }
    session.commit()  # end the read transaction before writing
    lowered = False
    try:
        for start in range(0, len(ids), batch_size):
            chunk = ids[start : start + batch_size]
            result.events_updated += retry_on_lock(
                lambda: _lower_batch(session, chunk, billing),  # noqa: B023 — runs at once
                session=session,
                action_desc="reasoning repair batch",
                max_retries=lock_profile.max_retries,
                initial_backoff=lock_profile.initial_backoff,
            )
        lowered = True
        _rebuild_pending(session, result, lock_profile)
    finally:
        if not lowered:
            try:
                session.rollback()
                _rebuild_pending(session, result, lock_profile)
            except Exception as exc:  # noqa: BLE001 — the original failure must win
                session.rollback()
                logger.warning("Could not rebuild after a failed reasoning repair: %s", exc)
    return result
