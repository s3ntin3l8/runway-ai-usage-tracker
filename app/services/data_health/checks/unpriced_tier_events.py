"""Data Health `unpriced_tier_events`: events that ran in a priced service tier
(fast mode, batch) on a model whose price row publishes no multiplier for it, or
in a tier Runway does not recognise.

Such an event is billed at the standard rate (see `cost_calculator`), so a
fast-mode call is under-costed and a batch call over-costed with nothing else
to say so. Read-only: the fix is a published multiplier in
`pricing_seed._TIER_MULTIPLIERS` (a hand-set `fast_multiplier` /
`batch_multiplier` on the row also works); the `stale_priced_models` fix then
recomputes the affected estimates.

Anthropic's `service_tier="priority"` (the Priority Tier commitment) is not a
priced tier and is never reported.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime

from sqlalchemy import case, func
from sqlmodel import Session, col, select

from app.models.db import UsageEvent
from app.services.cost_calculator import PricingIndex, resolve_price_row
from app.services.data_health.base import Check, CheckReport, Finding, FindingGroup, Severity
from app.services.pricing_tier import BATCH, FAST, missing_tier

_KNOWN_TIERS = ("standard", "priority", BATCH)


class UnpricedTierEventsCheck(Check):
    id = "unpriced_tier_events"
    title = "Fast-mode or batch usage is billed at the standard rate"
    description = (
        "Events that ran in fast mode, in batch, or in a service tier Runway does not "
        "know, on a model with no published rate for that tier."
    )
    impact = (
        "Their cost uses the standard rate: fast-mode usage is under-counted and batch "
        "usage over-counted."
    )
    recommended_action = (
        "Add the model's fast/batch multiplier to the pricing seed, then recompute the "
        "estimates under 'Some stored cost estimates use an outdated rate'."
    )
    severity = Severity.WARN

    def detect(self, session: Session) -> CheckReport:
        label = case(
            (col(UsageEvent.speed) == FAST, FAST),
            (col(UsageEvent.service_tier) == BATCH, BATCH),
            else_=col(UsageEvent.service_tier),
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
                (col(UsageEvent.speed) == FAST)
                | (col(UsageEvent.service_tier) == BATCH)
                | (
                    col(UsageEvent.service_tier).is_not(None)
                    & col(UsageEvent.service_tier).not_in(_KNOWN_TIERS)
                ),
            )
            .group_by(UsageEvent.provider_id, UsageEvent.model_id, label, day)
        ).all()
        if not rows:
            return CheckReport(check_id=self.id, severity=self.severity, total_count=0, groups=[])

        index = PricingIndex.load(session)
        counts: dict[tuple[str, str, str], int] = defaultdict(int)
        for provider_id, model_id, tier, event_day, n in rows:
            if tier in (FAST, BATCH):
                ts = datetime.fromisoformat(str(event_day)).replace(tzinfo=UTC)
                price = resolve_price_row(session, provider_id, model_id, ts, index=index)
                # No row at all is `unpriced_models`' finding, not this one's.
                if price is None:
                    continue
                speed, service_tier = (FAST, None) if tier == FAST else (None, BATCH)
                if missing_tier(price, speed, service_tier) is None:
                    continue
            counts[(provider_id, model_id, str(tier))] += n

        groups = [
            FindingGroup(
                key=f"{provider_id}/{model_id}/{tier}",
                label=f"{provider_id}/{model_id}: {n} event(s) in tier '{tier}'",
                count=n,
                fixable=False,
                not_fixable_reason=(
                    "add the model's multiplier to pricing_seed._TIER_MULTIPLIERS "
                    "(or set it on the pricing row); this check only reports"
                ),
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
            for (provider_id, model_id, tier), n in sorted(counts.items())
        ]
        return CheckReport(
            check_id=self.id,
            severity=self.severity,
            total_count=sum(g.count for g in groups),
            groups=groups,
        )
