"""Data Health `unpriced_tier_events`: events that ran in a service tier Runway
has no price for, so they are billed at the standard rate (see
`cost_calculator`) with nothing else to say so. Read-only. Two kinds:

- Fast mode or batch on a model whose price row publishes no multiplier for it:
  a fast-mode call is under-costed and a batch call over-costed. The fix is a
  published multiplier in `pricing_seed._TIER_MULTIPLIERS` (a hand-set
  `fast_multiplier` / `batch_multiplier` on the row also works); the
  `stale_priced_models` fix then recomputes the affected estimates.
- Any other `service_tier` (OpenAI `flex`, say) on an event that is not in fast
  mode: Runway has no rate for the tier at all, so this finding only makes it
  visible and cannot be cleared from here.

Anthropic's `service_tier="priority"` (the Priority Tier commitment) is not a
per-token premium and is never listed.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from datetime import UTC, datetime

from sqlalchemy import case, func
from sqlmodel import Session, col, select

from app.models.db import UsageEvent
from app.services.cost_calculator import PricingIndex, resolve_price_row
from app.services.data_health.base import Check, CheckReport, Finding, FindingGroup, Severity
from app.services.pricing_tier import BATCH, FAST, missing_tier


class UnpricedTierEventsCheck(Check):
    id = "unpriced_tier_events"
    title = "Some service-tier usage is billed at the standard rate"
    description = (
        "Events that ran in fast mode or in batch on a model with no published rate for that "
        "tier, or in another service tier Runway has no rate for."
    )
    impact = (
        "Their cost uses the standard rate, so it can be wrong: fast-mode usage is "
        "under-counted and batch usage over-counted."
    )
    recommended_action = (
        "For fast mode and batch, add the model's multiplier to the pricing seed, then "
        "recompute the estimates under 'Some stored cost estimates use an outdated rate'. "
        "Other tiers are only reported: Runway cannot price them yet."
    )
    severity = Severity.WARN

    def detect(self, session: Session) -> CheckReport:
        groups = [
            self._group(
                provider_id,
                model_id,
                tier,
                n,
                "add the model's multiplier to pricing_seed._TIER_MULTIPLIERS "
                "(or set it on the pricing row); this check only reports",
            )
            for (provider_id, model_id, tier), n in sorted(self._missing_multipliers(session))
        ] + [
            self._group(
                provider_id,
                model_id,
                tier,
                n,
                "Runway has no rate for this tier and bills it as standard",
            )
            for provider_id, model_id, tier, n in self._unknown_tiers(session)
        ]
        return CheckReport(
            check_id=self.id,
            severity=self.severity,
            total_count=sum(g.count for g in groups),
            groups=groups,
        )

    def _missing_multipliers(self, session: Session) -> Iterable[tuple[tuple[str, str, str], int]]:
        """Fast / batch events on a price row with no multiplier for the tier."""
        label = case(
            (col(UsageEvent.speed) == FAST, FAST),
            else_=BATCH,
        )
        day = func.date(UsageEvent.ts)
        rows = session.execute(
            select(  # type: ignore[call-overload]
                UsageEvent.provider_id,
                UsageEvent.model_id,
                label,
                day,
                func.count(),
            )
            .where(
                col(UsageEvent.model_id).is_not(None),
                (col(UsageEvent.speed) == FAST) | (col(UsageEvent.service_tier) == BATCH),
            )
            .group_by(UsageEvent.provider_id, UsageEvent.model_id, label, day)
        ).all()
        if not rows:
            return []

        index = PricingIndex.load(session)
        counts: dict[tuple[str, str, str], int] = defaultdict(int)
        for provider_id, model_id, tier, event_day, n in rows:
            ts = datetime.fromisoformat(str(event_day)).replace(tzinfo=UTC)
            price = resolve_price_row(session, provider_id, model_id, ts, index=index)
            # No row at all is `unpriced_models`' finding, not this one's.
            if price is None:
                continue
            speed, service_tier = (FAST, None) if tier == FAST else (None, BATCH)
            if missing_tier(price, speed, service_tier) is None:
                continue
            counts[(provider_id, model_id, str(tier))] += n

        return counts.items()

    def _unknown_tiers(self, session: Session) -> list[tuple[str, str, str, int]]:
        """Events in a tier no multiplier exists for. Fast-mode events are left to
        `_missing_multipliers`, since fast decides their rate."""
        key = (col(UsageEvent.provider_id), col(UsageEvent.model_id), col(UsageEvent.service_tier))
        rows = session.execute(
            select(*key, func.count())  # type: ignore[call-overload]
            .where(
                col(UsageEvent.model_id).is_not(None),
                col(UsageEvent.service_tier).is_not(None),
                col(UsageEvent.service_tier).not_in(("standard", "priority", BATCH)),
                (col(UsageEvent.speed).is_(None)) | (col(UsageEvent.speed) != FAST),
            )
            .group_by(*key)
            .order_by(*key)
        ).all()
        return [tuple(row) for row in rows]

    @staticmethod
    def _group(
        provider_id: str, model_id: str, tier: str, n: int, not_fixable_reason: str
    ) -> FindingGroup:
        return FindingGroup(
            key=f"{provider_id}/{model_id}/{tier}",
            label=f"{provider_id}/{model_id}: {n} event(s) in tier '{tier}'",
            count=n,
            fixable=False,
            not_fixable_reason=not_fixable_reason,
            samples=[
                Finding(
                    label=f"{provider_id}/{model_id}",
                    detail={
                        "provider_id": provider_id,
                        "model_id": model_id,
                        "tier": tier,
                        "events": n,
                    },
                )
            ],
        )
