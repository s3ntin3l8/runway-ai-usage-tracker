"""Data Health `reasoning_double_count`: reasoning tokens counted and priced twice.

See `app/services/maintenance/reasoning_double_count.py` for which events qualify.
"""

from __future__ import annotations

from typing import Any

from sqlmodel import Session

from app.services.data_health.base import (
    AsyncHook,
    Check,
    CheckReport,
    Finding,
    FindingGroup,
    FixPlan,
    FixResult,
    Severity,
)
from app.services.maintenance.reasoning_double_count import (
    ReasoningPlan,
    apply_reasoning_double_count,
    plan_reasoning_double_count,
)
from app.services.maintenance.retry import DATA_HEALTH_LOCK_PROFILE

GROUP_KEY = "reasoning"


def _samples(plan: ReasoningPlan) -> list[Finding]:
    return [Finding(label=event_id, detail={"event_id": event_id}) for event_id in plan.samples]


class ReasoningDoubleCountCheck(Check):
    id = "reasoning_double_count"
    title = "Reasoning tokens counted twice"
    description = (
        "Codex, Hermes or MiniMax Code events from an older sidecar, or OpenCode console "
        "events from an older server, whose output tokens still include the reasoning "
        "tokens that are also counted on their own."
    )
    impact = "Token totals and API-equivalent cost of this usage are too high."
    recommended_action = (
        "Update every sidecar, then take the reasoning tokens out of the stored output "
        "tokens and reprice the events."
    )
    severity = Severity.WARN

    def detect(self, session: Session) -> CheckReport:
        plan = plan_reasoning_double_count(session)
        if not plan.work:
            return CheckReport(check_id=self.id, severity=self.severity, total_count=0, groups=[])
        label = f"{plan.events} event(s) to correct"
        if plan.pending_rebuild:
            label += f", {plan.pending_rebuild} awaiting a rebuild"
        group = FindingGroup(
            key=GROUP_KEY,
            label=label,
            count=plan.work,
            fixable=True,
            samples=_samples(plan),
            detail={
                "events": plan.events,
                "tokens": plan.tokens,
                "pending_rebuild": plan.pending_rebuild,
                "left_unproven": plan.unproven,
            },
        )
        return CheckReport(
            check_id=self.id, severity=self.severity, total_count=plan.work, groups=[group]
        )

    def plan(self, session: Session, group_key: str, params: dict[str, Any]) -> FixPlan:
        plan = plan_reasoning_double_count(session)
        summary = (
            f"Remove {plan.tokens} doubly counted output token(s) from {plan.events} event(s), "
            "reprice them and rebuild the affected rollups and closed windows"
        )
        if plan.pending_rebuild:
            pending = f"{plan.pending_rebuild} event(s) lowered by an interrupted run"
            if plan.events:
                summary += f", also for {pending}"
            else:
                summary = f"Rebuild the affected rollups and closed windows for {pending}"
        if plan.unproven:
            summary += (
                f"; {plan.unproven} event(s) from a build that may already have corrected them "
                "are left as they are"
            )
        return FixPlan(
            check_id=self.id,
            group_key=group_key,
            summary=summary,
            counts={
                "events": plan.events,
                "tokens_output": plan.tokens,
                "cost_usd_before": round(plan.cost_usd, 4),
                "accounts": len(plan.accounts),
                "pending_rebuild": plan.pending_rebuild,
                "left_unproven": plan.unproven,
            },
            samples=_samples(plan),
            confirmation_text="I confirm the stored output token counts can be lowered.",
        )

    def apply(
        self, session: Session, group_key: str, params: dict[str, Any]
    ) -> tuple[FixResult, list[AsyncHook]]:
        result = apply_reasoning_double_count(session, lock_profile=DATA_HEALTH_LOCK_PROFILE)
        return (
            FixResult(
                check_id=self.id,
                group_key=group_key,
                summary=f"Corrected {result.events_updated} event(s)",
                counts={
                    "events_updated": result.events_updated,
                    "rollup_pairs_rebuilt": result.rollup_pairs_rebuilt,
                    "windows_rebuilt": result.windows_rebuilt,
                },
            ),
            [],
        )
