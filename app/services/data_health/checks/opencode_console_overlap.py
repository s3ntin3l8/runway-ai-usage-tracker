"""Data Health `opencode_console_overlap` check — an OpenCode account whose console log starts
later than the 30-day retention while the sidecar's own events fill the gap before it. See
`app/services/maintenance/opencode_console_overlap.py` for the fixer and why it replaces by window.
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
from app.services.maintenance.opencode_console_overlap import (
    OverlapPlan,
    apply_opencode_console_overlap,
    plan_opencode_console_overlap,
)


def _detail(plan: OverlapPlan) -> dict[str, Any]:
    return {
        "account_id": plan.account_id,
        "events": plan.events,
        "tokens": plan.tokens,
        "cost_usd": round(plan.cost_usd, 4),
        "backfill_from_ms": plan.backfill_from_ms,
        "covered_since_ms": plan.covered_since_ms,
        "scheduled": plan.pending,
    }


def _find(session: Session, account_id: str) -> OverlapPlan | None:
    return next(
        (p for p in plan_opencode_console_overlap(session) if p.account_id == account_id), None
    )


class OpenCodeConsoleOverlapCheck(Check):
    id = "opencode_console_overlap"
    title = "OpenCode history comes from the sidecar, not the console"
    description = (
        "The OpenCode console log covers an account only from the moment it was first read, because "
        "the account already held sidecar-reported events and reading the log back would count each "
        "request twice. The older sidecar events stay, and for a pooled key they can sit on the "
        "wrong account."
    )
    impact = (
        "Usage from before the console was read can be attributed to the wrong OpenCode account "
        "(one account holds the requests of both)."
    )
    recommended_action = (
        "Replace the sidecar's Go-tier events of the last 30 days with the console's exact "
        "per-account log. The swap happens on the following console reads (a large history takes "
        "several); nothing is deleted before the console's copy is stored."
    )
    severity = Severity.WARN

    def detect(self, session: Session, **_kwargs: Any) -> CheckReport:  # noqa: ANN401
        groups = [
            FindingGroup(
                key=plan.account_id,
                label=(
                    f"{plan.account_id}: {plan.events} sidecar event(s) the console log would replace"
                    + (" (scheduled)" if plan.pending else "")
                ),
                count=plan.events,
                fixable=True,
                samples=[Finding(label=plan.account_id, detail=_detail(plan))],
                detail=_detail(plan),
            )
            for plan in plan_opencode_console_overlap(session)
        ]
        return CheckReport(
            check_id=self.id,
            severity=self.severity,
            total_count=sum(g.count for g in groups),
            groups=groups,
        )

    def plan(self, session: Session, group_key: str, params: dict[str, Any]) -> FixPlan:
        plan = _find(session, group_key)
        if plan is None:
            raise ValueError(f"No replaceable OpenCode sidecar history for {group_key!r}")
        return FixPlan(
            check_id=self.id,
            group_key=group_key,
            summary=(
                f"Replace {plan.events} sidecar event(s) ({plan.tokens} tokens, "
                f"${plan.cost_usd:.2f}) of {group_key} with the console log over its following reads. "
                "Nothing is deleted until the console's copy is stored."
            ),
            counts={"events": plan.events, "tokens": plan.tokens},
            samples=[Finding(label=group_key, detail=_detail(plan))],
        )

    def apply(
        self, session: Session, group_key: str, params: dict[str, Any]
    ) -> tuple[FixResult, list[AsyncHook]]:
        result = apply_opencode_console_overlap(session, group_key)
        return (
            FixResult(
                check_id=self.id,
                group_key=group_key,
                summary=(
                    f"Scheduled the console backfill for {group_key}"
                    if result.scheduled
                    else f"Nothing to replace for {group_key}"
                ),
                counts={"scheduled": int(result.scheduled)},
            ),
            [],
        )
