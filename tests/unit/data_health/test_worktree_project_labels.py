"""Tests for app/services/data_health/checks/worktree_project_labels.py."""

from __future__ import annotations

import pytest
from sqlmodel import select

from app.models.db import UsageEvent
from app.services.data_health.checks.inconsistent_project_labels import (
    InconsistentProjectLabelsCheck,
)
from app.services.data_health.checks.worktree_project_labels import WorktreeProjectLabelsCheck
from app.services.maintenance.project_labels import (
    plan_session_relabels,
    plan_worktree_relabels,
)
from tests.unit.data_health.conftest import make_event, make_side_call

_KEY = "worktree_project_labels"


def _event(session, event_id: str, *, cwd: str, project: str, project_ref=None, sid="s1"):
    make_event(
        session,
        event_id=event_id,
        session_id=sid,
        cwd=cwd,
        project=project,
        project_ref=project_ref,
    )


def test_detect_reports_a_worktree_label(session):
    _event(session, "1", cwd="/home/u/repo/.wt/feat-x", project="feat-x")

    report = WorktreeProjectLabelsCheck().detect(session)

    assert report.total_count == 1
    assert report.groups[0].key == _KEY
    assert report.groups[0].fixable is True
    assert report.groups[0].samples[0].detail == {"from": "feat-x", "to": "repo", "rows": 1}


def test_detect_ignores_a_clean_label(session):
    _event(session, "1", cwd="/home/u/repo", project="repo")

    assert WorktreeProjectLabelsCheck().detect(session).groups == []


def test_plan_needs_a_confirmation_and_does_not_write(session):
    _event(session, "1", cwd="/home/u/repo/.wt/feat-x", project="feat-x")

    plan = WorktreeProjectLabelsCheck().plan(session, _KEY, {})

    assert plan.confirmation_text
    assert plan.counts["rows_to_relabel"] == 1
    assert session.exec(select(UsageEvent)).one().project == "feat-x"


def test_apply_relabels_and_a_rescan_finds_nothing(session):
    _event(session, "1", cwd="/home/u/repo/.wt/feat-x", project="feat-x")
    check = WorktreeProjectLabelsCheck()

    result, hooks = check.apply(session, _KEY, {})

    assert result.counts["rows_relabeled"] == 1
    assert hooks == []
    assert session.exec(select(UsageEvent)).one().project == "repo"
    assert check.detect(session).groups == []


def test_an_unknown_group_key_is_refused(session):
    _event(session, "1", cwd="/home/u/repo/.wt/feat-x", project="feat-x")
    check = WorktreeProjectLabelsCheck()

    assert check.plan(session, "other", {}).counts["rows_to_relabel"] == 0
    result, _ = check.apply(session, "other", {})

    assert result.counts["rows_relabeled"] == 0
    assert session.exec(select(UsageEvent)).one().project == "feat-x"


def test_it_and_inconsistent_project_labels_do_not_undo_each_other(session):
    _event(session, "1", cwd="/home/u/folder/.wt/x", project="x")
    _event(session, "2", cwd="/home/u/folder/.wt/x", project="real-repo", project_ref="real-repo")
    worktree, inconsistent = WorktreeProjectLabelsCheck(), InconsistentProjectLabelsCheck()

    worktree.apply(session, _KEY, {})

    assert inconsistent.detect(session).groups == []
    assert {e.project for e in session.exec(select(UsageEvent)).all()} == {"real-repo"}


def test_plain_subfolder_drift_is_not_reported_or_rewritten(session):
    _event(session, "1", cwd="/home/u/alpha", project="alpha", sid="s2")
    _event(session, "2", cwd="/home/u/alpha/src", project="src", sid="s2")
    check = WorktreeProjectLabelsCheck()

    assert check.detect(session).groups == []
    check.apply(session, _KEY, {})

    assert {e.project for e in session.exec(select(UsageEvent)).all()} == {"alpha", "src"}


def test_a_configured_pattern_makes_a_sibling_worktree_relabel(session):
    import json

    from app.models.db import SystemConfig
    from app.services.worktree_patterns import invalidate_worktree_patterns

    _event(session, "1", cwd="/home/u/repo-wt/213-cross-host/app", project="app")
    check = WorktreeProjectLabelsCheck()
    assert check.detect(session).groups == []

    session.add(SystemConfig(worktree_patterns_json=json.dumps(["*-wt"])))
    session.commit()
    invalidate_worktree_patterns()

    report = check.detect(session)
    assert report.total_count == 1
    assert report.groups[0].samples[0].detail == {"from": "app", "to": "repo", "rows": 1}
    check.apply(session, _KEY, {})
    assert session.exec(select(UsageEvent)).one().project == "repo"
    assert check.detect(session).groups == []


def test_the_scope_prefilter_handles_like_metacharacters(session):
    import json

    from app.models.db import SystemConfig

    session.add(SystemConfig(worktree_patterns_json=json.dumps(["a_b%", "x*y"])))
    session.commit()
    _event(session, "1", cwd="/home/u/repo/a_b%/s", project="s")
    _event(session, "2", cwd="/home/u/repo2/xzzy", project="xzzy", sid="s2")
    _event(session, "3", cwd="/home/u/repo3/aXb%/s", project="s", sid="s3")

    plan = WorktreeProjectLabelsCheck().detect(session)
    assert plan.total_count == 2


def test_a_session_that_moved_into_a_worktree_is_labelled_by_its_repository(session):
    """The session started in the parent folder and then moved into a worktree
    of `demo-repo`. The parent folder is shallower, so the shallowest-cwd rule
    would label the session after it."""
    _event(session, "1", cwd="/home/u", project="u")
    _event(session, "2", cwd="/home/u/demo-repo/.wt/feat-x", project="demo-repo")

    check = WorktreeProjectLabelsCheck()

    report = check.detect(session)
    assert report.total_count == 1
    assert report.groups[0].samples[0].detail == {"from": "u", "to": "demo-repo", "rows": 1}

    check.apply(session, _KEY, {})
    assert {e.project for e in session.exec(select(UsageEvent)).all()} == {"demo-repo"}
    assert check.detect(session).groups == []


def test_both_planners_agree_on_a_session_that_moved_into_a_worktree(session):
    """`worktree_project_labels` and `inconsistent_project_labels` share one
    planner, so they cannot name different targets for the same session."""
    _event(session, "1", cwd="/home/u", project="u")
    _event(session, "2", cwd="/home/u/demo-repo/.wt/feat-x", project="demo-repo")

    worktree = plan_worktree_relabels(session)
    session_wide = plan_session_relabels(session)

    assert [r.canonical for r in worktree.relabels] == ["demo-repo"]
    assert [r.canonical for r in session_wide.relabels] == ["demo-repo"]


def _settle(session, checks):
    """Apply every finding once, in the given order, then rescan."""
    for check in checks:
        check.apply(session, check.id, {})
    return {check.id: check.detect(session).total_count for check in checks}


@pytest.mark.parametrize("worktree_first", [True, False])
def test_the_two_repairs_converge_when_only_another_session_reported_the_repository(
    session, worktree_first
):
    """The rows of an old session carry no `project_ref`; a newer session in the
    same directory reported one. Deriving the old session from its path alone
    wrote the folder's name back after every repository repair."""
    root = "/home/u/branchDAM"
    _event(session, "1", cwd=root, project="branchDAM", sid="old")
    _event(session, "2", cwd=f"{root}/.wt/x", project="branchDAM", sid="old")
    _event(session, "3", cwd=f"{root}/app", project="app", sid="old")
    _event(session, "4", cwd=root, project="branchdam", project_ref="branchdam", sid="new")
    checks = [WorktreeProjectLabelsCheck(), InconsistentProjectLabelsCheck()]

    left = _settle(session, checks if worktree_first else checks[::-1])

    assert set(left.values()) == {0}
    assert {e.project for e in session.exec(select(UsageEvent)).all()} == {"branchdam"}


@pytest.mark.parametrize("worktree_first", [True, False])
def test_the_two_repairs_converge_on_a_directory_of_another_repository(session, worktree_first):
    """One session, two repositories: the unreported row in the second repository's
    directory follows that directory in both repairs."""
    _event(session, "1", cwd="/home/u/a/.wt/x", project="a", project_ref="a")
    _event(session, "2", cwd="/home/u/b", project="old-b")
    _event(session, "3", cwd="/home/u/b", project="b", project_ref="b", sid="s2")
    checks = [WorktreeProjectLabelsCheck(), InconsistentProjectLabelsCheck()]

    left = _settle(session, checks if worktree_first else checks[::-1])

    assert set(left.values()) == {0}
    assert [e.project for e in session.exec(select(UsageEvent).order_by(UsageEvent.id))] == [
        "a",
        "b",
        "b",
    ]


def test_the_repository_of_another_host_is_not_used(session):
    _event(session, "1", cwd="/home/u/repo/.wt/x", project="x")
    make_event(
        session,
        event_id="2",
        session_id="s2",
        sidecar_id="other-host",
        cwd="/home/u/repo",
        project="elsewhere",
        project_ref="elsewhere",
    )

    WorktreeProjectLabelsCheck().apply(session, _KEY, {})

    assert session.exec(select(UsageEvent.project).where(UsageEvent.session_id == "s1")).all() == [
        "repo"
    ]


def test_an_unlabelled_side_call_is_not_a_worktree_label(session):
    _event(session, "1", cwd="/home/u/repo/.wt/x", project="repo")
    make_side_call(session, event_id="a")

    assert WorktreeProjectLabelsCheck().detect(session).groups == []


def test_a_side_call_labelled_after_a_worktree_is_still_repaired(session):
    _event(session, "1", cwd="/home/u/repo/.wt/x", project="x")
    make_side_call(session, event_id="a", project="x")

    assert WorktreeProjectLabelsCheck().detect(session).total_count == 2


def test_a_side_call_keeps_the_repository_it_was_made_in(session):
    """The session moved on to another repository; the call stays where it was."""
    _event(session, "1", cwd="/home/u/a/.wt/x", project="a", project_ref="a")
    make_side_call(session, event_id="a", project="a")
    _event(session, "2", cwd="/home/u/b", project="b", project_ref="b")

    assert WorktreeProjectLabelsCheck().detect(session).groups == []
