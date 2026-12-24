"""Data Health `side_call_project_labels` check — Claude Code side calls without
a project although their session has one.

The telemetry events carry a session but no working directory. The ingestor
gives new ones their session's label; this check offers the same repair for the
rows stored before it did. The rule lives in
`app/services/maintenance/side_call_labels.py` and is shared by both.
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
from app.services.maintenance.side_call_labels import (
    SideCallLabelPlan,
    apply_side_call_labels,
    plan_side_call_labels,
)

_GROUP = "side_call_project_labels"

_STALE_SUMMARY = "This finding is stale — rescan to see the current groups."


def _samples(plan: SideCallLabelPlan) -> list[Finding]:
    """The labels with the most rows first."""
    ranked = sorted(plan.row_ids.items(), key=lambda item: (-len(item[1]), item[0]))
    return [
        Finding(label=label, detail={"to": label, "rows": len(ids)}) for label, ids in ranked[:10]
    ]


class SideCallProjectLabelsCheck(Check):
    id = "side_call_project_labels"
    title = "Claude Code background calls carry no project label"
    description = (
        "Claude Code's background calls (session titles, summaries, prompt suggestions, ...) "
        "were stored without a project, although the session they ran in has one."
    )
    impact = "Their usage is missing from the project they belong to."
    recommended_action = (
        "Give the calls the project of their session. New calls get it when they arrive; this "
        "repairs the ones stored earlier. Only the label changes, so no total moves."
    )
    severity = Severity.WARN

    def detect(self, session: Session) -> CheckReport:
        plan = plan_side_call_labels(session)
        groups: list[FindingGroup] = []
        if plan.total:
            groups.append(
                FindingGroup(
                    key=_GROUP,
                    label=f"{plan.total} background call(s) without a project label",
                    count=plan.total,
                    fixable=True,
                    samples=_samples(plan),
                    detail={"sessions": plan.sessions, "labels": len(plan.row_ids)},
                )
            )
        return CheckReport(
            check_id=self.id,
            severity=self.severity,
            total_count=plan.total,
            groups=groups,
        )

    def plan(self, session: Session, group_key: str, params: dict[str, Any]) -> FixPlan:
        if group_key != _GROUP:
            return FixPlan(
                check_id=self.id,
                group_key=group_key,
                summary=_STALE_SUMMARY,
                counts={"rows_to_relabel": 0},
            )
        plan = plan_side_call_labels(session)
        return FixPlan(
            check_id=self.id,
            group_key=group_key,
            summary=(
                f"Label {plan.total} background call(s) with the project of their session "
                f"({plan.sessions} session(s))"
            ),
            counts={"rows_to_relabel": plan.total, "sessions": plan.sessions},
            samples=_samples(plan),
        )

    def apply(
        self, session: Session, group_key: str, params: dict[str, Any]
    ) -> tuple[FixResult, list[AsyncHook]]:
        if group_key != _GROUP:
            return (
                FixResult(
                    check_id=self.id,
                    group_key=group_key,
                    summary=_STALE_SUMMARY,
                    counts={"rows_relabeled": 0},
                ),
                [],
            )
        # Re-plan at apply time: rows may have been collected since the scan.
        result = apply_side_call_labels(session, plan_side_call_labels(session))
        return (
            FixResult(
                check_id=self.id,
                group_key=group_key,
                summary=f"Labelled {result.relabeled} background call(s).",
                counts={"rows_relabeled": result.relabeled, "sessions": result.sessions},
            ),
            [],
        )
