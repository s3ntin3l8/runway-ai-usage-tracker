"""Data Health `case_split_project_labels` check — one Windows folder stored as
two projects whose names differ only in case.

A Windows file system ignores case, so `D:\\x\\Repo` and `D:\\x\\repo` are the
same folder. A client that logged its working directory with different casing
gave the folder two labels (`Repo` and `repo`), and the project is split across
two buckets. The sidecar now sends the on-disk casing, so new events agree;
the events stored before it keep their split labels.

The server never case-folds a label in general: on POSIX, `/home/u/Repo` and
`/home/u/repo` can be two repositories. So a candidate is offered only when
**every** row of every spelling carries a Windows-shaped working directory; one
POSIX or missing `cwd` and it is left alone. Every spelling must also have been
logged in the same folder on the same host as the canonical one, and a candidate
that `path_shaped_projects` or `worktree_project_labels` would relabel back is
skipped, so those repairs never undo each other. The consolidation script
(`scripts/consolidate_session_projects.py`) relabels every session from its
cwds and can write the old spelling back: run it before this repair, not after.

One finding group per candidate, keyed by the lowercased label, so each merge
can be reviewed and applied on its own.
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
from app.services.maintenance.project_labels import (
    CaseSplitLabel,
    CaseSplitLabelPlan,
    apply_case_split_labels,
    plan_case_split_labels,
)

#: The wording for a group key this check does not know. One string, so the
#: plan and the result the UI shows side by side cannot drift apart.
_STALE_SUMMARY = "This finding is stale — rescan to see the current groups."


def _stale_plan(check_id: str, group_key: str) -> FixPlan:
    """The plan for a group key this check does not know."""
    return FixPlan(
        check_id=check_id,
        group_key=group_key,
        summary=_STALE_SUMMARY,
        counts={"rows_to_relabel": 0},
    )


def _stale_result(check_id: str, group_key: str) -> FixResult:
    """The result for a group key this check does not know."""
    return FixResult(
        check_id=check_id,
        group_key=group_key,
        summary=_STALE_SUMMARY,
        counts={"rows_relabeled": 0},
    )


def _merge_summary(candidate: CaseSplitLabel) -> str:
    """`Merge `repo` (12 events) into `Repo` (40 events)`."""
    canonical_rows = candidate.spellings[0][1]
    others = ", ".join(
        f"`{spelling}` ({rows} events)" for spelling, rows in candidate.spellings[1:]
    )
    return f"Merge {others} into `{candidate.canonical}` ({canonical_rows} events)"


def _candidate(plan: CaseSplitLabelPlan, group_key: str) -> CaseSplitLabel | None:
    """The plan's candidate for `group_key`, or None when it is no longer one."""
    return next((c for c in plan.candidates if c.key == group_key), None)


class CaseSplitProjectLabelsCheck(Check):
    id = "case_split_project_labels"
    title = "A Windows project is split by the case of its name"
    description = (
        "Some usage events from a Windows folder are labelled with one spelling of the "
        "project name and others with a spelling that differs only in case, because "
        "clients logged the working directory with different casing."
    )
    impact = (
        "The same project is counted twice in the Top Projects ranking and shows up under "
        "two names in the Sessions view."
    )
    recommended_action = (
        "Move the rows onto the spelling the newest event carries — the folder's on-disk "
        "name. Only projects whose every event comes from a Windows path are offered; the "
        "working directory is kept, so no total moves."
    )
    severity = Severity.WARN
    # No `blocked_by = ("path_shaped_projects",)`: a path-shaped label pair is
    # already refused by the folder gate (no cwd segment spells a path), and a
    # path-shaped row with no usable cwd never clears that check, so the
    # dependency would block this repair for good on such an install.

    def detect(self, session: Session) -> CheckReport:
        # The detection reuses the repair's own query, so the check and the fix
        # can never disagree about what counts as a case split.
        plan = plan_case_split_labels(session)
        groups = [
            FindingGroup(
                key=candidate.key,
                label=_merge_summary(candidate),
                count=len(candidate.row_ids),
                fixable=True,
                samples=[
                    Finding(label=f"{spelling} ({rows} events)", detail={})
                    for spelling, rows in candidate.spellings[:10]
                ],
                detail={
                    "canonical": candidate.canonical,
                    "spellings": len(candidate.spellings),
                    "rows": len(candidate.row_ids),
                },
            )
            for candidate in plan.candidates
        ]
        return CheckReport(
            check_id=self.id,
            severity=self.severity,
            total_count=sum(g.count for g in groups),
            groups=groups,
        )

    def plan(self, session: Session, group_key: str, params: dict[str, Any]) -> FixPlan:
        candidate = _candidate(plan_case_split_labels(session), group_key)
        if candidate is None:
            # A key from an older scan (or a candidate a new POSIX row ruled
            # out) must not fall through to a relabel: it is refused.
            return _stale_plan(self.id, group_key)
        return FixPlan(
            check_id=self.id,
            group_key=group_key,
            summary=_merge_summary(candidate),
            counts={
                "rows_to_relabel": len(candidate.row_ids),
                "spellings": len(candidate.spellings),
            },
            samples=[
                Finding(label=f"{spelling} → {candidate.canonical} ({rows} events)", detail={})
                for spelling, rows in candidate.spellings[1:11]
            ],
        )

    def apply(
        self, session: Session, group_key: str, params: dict[str, Any]
    ) -> tuple[FixResult, list[AsyncHook]]:
        # Re-plan at apply time: rows may have been collected since the scan,
        # and a new POSIX row must still rule the candidate out.
        candidate = _candidate(plan_case_split_labels(session), group_key)
        if candidate is None:
            # See `plan`: an unknown key is refused, never guessed at.
            return (_stale_result(self.id, group_key), [])
        result = apply_case_split_labels(
            session, CaseSplitLabelPlan(total=len(candidate.row_ids), candidates=[candidate])
        )
        return (
            FixResult(
                check_id=self.id,
                group_key=group_key,
                summary=f"Moved {result.relabeled} row(s) onto `{candidate.canonical}`.",
                counts={"rows_relabeled": result.relabeled},
            ),
            [],
        )
