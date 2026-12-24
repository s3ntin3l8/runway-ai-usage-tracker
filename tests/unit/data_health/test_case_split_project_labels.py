"""Tests for app/services/data_health/checks/case_split_project_labels.py."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlmodel import select

from app.models.db import UsageEvent
from app.services.data_health.checks.case_split_project_labels import (
    CaseSplitProjectLabelsCheck,
)
from app.services.data_health.checks.path_shaped_projects import PathShapedProjectsCheck
from app.services.data_health.checks.worktree_project_labels import (
    WorktreeProjectLabelsCheck,
)
from app.services.data_health.registry import BY_ID
from app.services.project_label import is_drive_path
from tests.unit.data_health.conftest import make_event, make_side_call

_T0 = datetime(2026, 9, 1, tzinfo=UTC)


def _check() -> CaseSplitProjectLabelsCheck:
    return CaseSplitProjectLabelsCheck()


def _event(session, event_id: str, *, project: str, cwd: str | None, minutes: int = 0) -> None:
    make_event(
        session,
        event_id=event_id,
        session_id=f"s{event_id}",
        cwd=cwd,
        project=project,
        ts=_T0 + timedelta(minutes=minutes),
    )


def _projects(session) -> dict[str, str | None]:
    return {r.event_id: r.project for r in session.exec(select(UsageEvent)).all()}


def _seed_windows_split(session) -> None:
    """`repo` on two older rows, `Repo` on the three newer ones."""
    _event(session, "1", project="repo", cwd=r"D:\Projects\repo", minutes=0)
    _event(session, "2", project="repo", cwd=r"d:\Projects\repo\app", minutes=1)
    _event(session, "3", project="Repo", cwd=r"D:\Projects\Repo", minutes=2)
    _event(session, "4", project="Repo", cwd="D:/Projects/Repo", minutes=3)
    _event(session, "5", project="Repo", cwd=r"D:\Projects\Repo", minutes=4)


def test_it_is_registered():
    assert isinstance(BY_ID["case_split_project_labels"], CaseSplitProjectLabelsCheck)


def test_windows_split_is_one_finding(session):
    _seed_windows_split(session)

    report = _check().detect(session)

    assert report.total_count == 2
    assert len(report.groups) == 1
    group = report.groups[0]
    assert group.key == "repo"
    assert group.fixable is True
    assert group.label == "Merge `repo` (2 events) into `Repo` (3 events)"


def test_plan_is_read_only(session):
    _seed_windows_split(session)

    plan = _check().plan(session, "repo", {})

    assert plan.counts["rows_to_relabel"] == 2
    assert plan.summary == "Merge `repo` (2 events) into `Repo` (3 events)"
    assert _projects(session)["msg_1"] == "repo"


def test_apply_moves_every_row_onto_the_newest_spelling_and_clears_the_finding(session):
    _seed_windows_split(session)

    result, hooks = _check().apply(session, "repo", {})

    assert result.counts["rows_relabeled"] == 2
    assert hooks == []
    assert set(_projects(session).values()) == {"Repo"}
    assert _check().detect(session).total_count == 0
    # The working directory the client reported is never rewritten.
    ev = session.exec(select(UsageEvent).where(UsageEvent.event_id == "msg_1")).one()
    assert ev.cwd == r"D:\Projects\repo"


def test_the_newest_event_wins_even_when_outnumbered(session):
    for i in range(3):
        _event(session, f"old{i}", project="Repo", cwd=r"D:\x\Repo", minutes=i)
    _event(session, "new", project="repo", cwd=r"D:\x\repo", minutes=10)

    _check().apply(session, "repo", {})

    assert set(_projects(session).values()) == {"repo"}


def test_three_spellings_merge_into_one(session):
    _event(session, "1", project="REPO", cwd=r"C:\x\REPO", minutes=0)
    _event(session, "2", project="repo", cwd=r"C:\x\repo", minutes=1)
    _event(session, "3", project="Repo", cwd=r"C:\x\Repo", minutes=2)

    report = _check().detect(session)
    assert (
        report.groups[0].label
        == "Merge `repo` (1 events), `REPO` (1 events) into `Repo` (1 events)"
    )

    _check().apply(session, "repo", {})

    assert set(_projects(session).values()) == {"Repo"}


def test_posix_split_is_not_a_finding(session):
    _event(session, "1", project="repo", cwd="/home/u/repo", minutes=0)
    _event(session, "2", project="Repo", cwd="/home/u/Repo", minutes=1)

    assert _check().detect(session).groups == []
    assert _check().plan(session, "repo", {}).counts["rows_to_relabel"] == 0


@pytest.mark.parametrize(
    "odd_cwd",
    ["/home/u/repo", None, r"\\server\share\repo", "/d:/repo"],
    ids=["posix", "missing", "unc", "posix-with-colon"],
)
def test_one_non_windows_row_rules_the_candidate_out(session, odd_cwd):
    _seed_windows_split(session)
    _event(session, "odd", project="repo", cwd=odd_cwd, minutes=-5)

    assert _check().detect(session).groups == []

    result, _hooks = _check().apply(session, "repo", {})

    assert result.counts["rows_relabeled"] == 0
    assert _projects(session)["msg_1"] == "repo"


def test_one_candidate_is_applied_without_touching_another(session):
    _seed_windows_split(session)
    _event(session, "a1", project="other", cwd=r"E:\other", minutes=0)
    _event(session, "a2", project="Other", cwd=r"E:\Other", minutes=1)

    assert {g.key for g in _check().detect(session).groups} == {"repo", "other"}

    _check().apply(session, "repo", {})

    projects = _projects(session)
    assert projects["msg_a1"] == "other"
    assert projects["msg_a2"] == "Other"
    assert [g.key for g in _check().detect(session).groups] == ["other"]


def test_a_single_spelling_is_not_a_finding(session):
    _event(session, "1", project="Repo", cwd=r"D:\x\Repo")
    _event(session, "2", project="Repo", cwd=r"D:\x\repo")

    assert _check().detect(session).groups == []


def test_apply_is_idempotent(session):
    _seed_windows_split(session)

    _check().apply(session, "repo", {})
    result, _hooks = _check().apply(session, "repo", {})

    assert result.counts["rows_relabeled"] == 0
    assert set(_projects(session).values()) == {"Repo"}


def test_an_unknown_group_key_is_refused(session):
    _seed_windows_split(session)

    plan = _check().plan(session, "some-older-key", {})
    result, _hooks = _check().apply(session, "some-older-key", {})

    assert plan.counts["rows_to_relabel"] == 0
    assert result.counts["rows_relabeled"] == 0
    assert _projects(session)["msg_1"] == "repo"


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        (r"D:\x", True),
        ("d:/x", True),
        ("D:", True),
        ("/d:/x", False),
        (r"\\srv\share", False),
        ("/home/u/repo", False),
        ("D:x", False),
        ("", False),
        (None, False),
    ],
)
def test_is_drive_path(path, expected):
    assert is_drive_path(path) is expected


def test_a_reported_repository_in_another_spelling_rules_the_candidate_out(session):
    """The session relabels follow `project_ref`; a merge against it would ping-pong."""
    make_event(
        session,
        event_id="1",
        session_id="s1",
        cwd=r"D:\x\Repo",
        project="Repo",
        project_ref="Repo",
        ts=_T0,
    )
    _event(session, "2", project="repo", cwd=r"D:\x\repo", minutes=5)

    assert _check().detect(session).groups == []


def test_a_reported_repository_in_the_canonical_spelling_is_merged(session):
    _event(session, "1", project="repo", cwd=r"D:\x\repo", minutes=0)
    make_event(
        session,
        event_id="2",
        session_id="s2",
        cwd=r"D:\x\Repo",
        project="Repo",
        project_ref="Repo",
        ts=_T0 + timedelta(minutes=5),
    )

    _check().apply(session, "repo", {})

    assert set(_projects(session).values()) == {"Repo"}


def test_the_merge_does_not_fight_the_worktree_relabel(session):
    """After the merge, `worktree_project_labels` has nothing to move back."""
    make_event(
        session,
        event_id="1",
        session_id="s1",
        cwd=r"d:\x\repo\.wt\feat",
        project="repo",
        ts=_T0,
    )
    make_event(
        session,
        event_id="2",
        session_id="s1",
        cwd=r"D:\x\Repo",
        project="Repo",
        ts=_T0 + timedelta(minutes=1),
    )

    _check().apply(session, "repo", {})

    assert WorktreeProjectLabelsCheck().detect(session).groups == []
    assert _check().detect(session).groups == []


def _session_event(
    session, event_id: str, *, session_id: str, project: str, cwd: str, minutes: int
):
    make_event(
        session,
        event_id=event_id,
        session_id=session_id,
        cwd=cwd,
        project=project,
        ts=_T0 + timedelta(minutes=minutes),
    )


def test_a_session_whose_root_derives_the_old_spelling_is_left_to_the_session_relabel(session):
    """The worktree relabel derives `repo` from the old-cased root: merging onto
    `Repo` would be written straight back, so the candidate is not offered."""
    _session_event(session, "1", session_id="s1", project="repo", cwd=r"d:\x\repo", minutes=0)
    _session_event(
        session, "2", session_id="s1", project="repo", cwd=r"d:\x\repo\.wt\feat", minutes=1
    )
    _session_event(session, "3", session_id="s1", project="Repo", cwd=r"D:\x\Repo\deep", minutes=2)

    assert _check().detect(session).groups == []
    result, _hooks = _check().apply(session, "repo", {})
    assert result.counts["rows_relabeled"] == 0

    # The worktree relabel settles the session on one label, and the two
    # checks then agree.
    WorktreeProjectLabelsCheck().apply(
        session, WorktreeProjectLabelsCheck().detect(session).groups[0].key, {}
    )
    assert set(_projects(session).values()) == {"repo"}
    assert WorktreeProjectLabelsCheck().detect(session).groups == []
    assert _check().detect(session).groups == []


def test_a_session_outside_the_session_relabels_scope_does_not_block_the_merge(session):
    """No worktree cwd and no path-shaped label: no session relabel touches it."""
    _session_event(session, "1", session_id="s1", project="repo", cwd=r"d:\x\repo", minutes=0)
    _session_event(session, "2", session_id="s1", project="Repo", cwd=r"D:\x\Repo\deep", minutes=1)

    _check().apply(session, "repo", {})

    assert set(_projects(session).values()) == {"Repo"}


def test_spellings_from_two_folders_are_not_merged(session):
    _event(session, "1", project="Repo", cwd=r"D:\a\Repo", minutes=1)
    _event(session, "2", project="repo", cwd=r"D:\b\repo", minutes=0)

    assert _check().detect(session).groups == []


def test_spellings_from_two_hosts_are_not_merged(session):
    make_event(
        session,
        event_id="1",
        session_id="s1",
        sidecar_id="hostA",
        cwd=r"E:\work\Repo",
        project="Repo",
        ts=_T0 + timedelta(minutes=1),
    )
    make_event(
        session,
        event_id="2",
        session_id="s2",
        sidecar_id="hostB",
        cwd=r"E:\work\repo",
        project="repo",
        ts=_T0,
    )

    assert _check().detect(session).groups == []


def test_a_spelling_with_an_extra_folder_rules_the_candidate_out(session):
    """One shared folder is not enough: every folder must be the canonical's."""
    _seed_windows_split(session)
    _event(session, "elsewhere", project="repo", cwd=r"D:\Other\repo", minutes=-1)

    assert _check().detect(session).groups == []


def test_a_path_shaped_pair_is_not_offered(session):
    _event(session, "1", project=r"d:\x\repo", cwd=r"d:\x\repo", minutes=0)
    _event(session, "2", project=r"D:\x\Repo", cwd=r"D:\x\Repo", minutes=1)

    assert _check().detect(session).groups == []


def test_an_unfixable_path_shaped_row_does_not_block_the_merge(session):
    """A path-shaped label with no cwd never clears its own check, so the merge
    must not wait for it (the dependency `_scan_sync` computes stays empty)."""
    _event(session, "1", project=r"d:\x\other", cwd=None, minutes=0)
    _event(session, "2", project="repo", cwd=r"D:\x\repo", minutes=1)
    _event(session, "3", project="Repo", cwd=r"D:\x\Repo", minutes=2)

    path_shaped = PathShapedProjectsCheck()
    assert path_shaped.detect(session).total_count > 0
    for group in path_shaped.detect(session).groups:
        path_shaped.apply(session, group.key, {})
    assert path_shaped.detect(session).total_count > 0

    reports = {"path_shaped_projects": path_shaped.detect(session)}
    blocked = [
        dep for dep in _check().blocked_by if reports.get(dep) and reports[dep].total_count > 0
    ]
    assert blocked == []

    _check().apply(session, "repo", {})
    assert set(_projects(session).values()) == {r"d:\x\other", "Repo"}


def test_a_side_call_without_a_cwd_moves_with_its_spelling(session):
    """A telemetry side call never has a cwd; it must not block the merge."""
    _seed_windows_split(session)
    make_side_call(session, event_id="1", project="repo", ts=_T0)

    report = _check().detect(session)
    assert report.total_count == 3
    _check().apply(session, report.groups[0].key, {})

    assert set(_projects(session).values()) == {"Repo"}
