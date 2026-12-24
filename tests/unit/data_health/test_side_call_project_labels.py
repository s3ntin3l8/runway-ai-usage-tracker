"""Tests for app/services/data_health/checks/side_call_project_labels.py."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlmodel import select

from app.models.db import UsageEvent
from app.services.data_health.checks.side_call_project_labels import SideCallProjectLabelsCheck
from app.services.data_health.registry import BY_ID
from tests.unit.data_health.conftest import make_event, make_side_call

_KEY = "side_call_project_labels"
_T0 = datetime(2026, 12, 1, tzinfo=UTC)


def _located(session, event_id: str, project: str, *, minutes: int = 0, **kw):
    make_event(
        session,
        event_id=event_id,
        ts=_T0 + timedelta(minutes=minutes),
        project=project,
        **{"provider_id": "anthropic", "session_id": "s1", "cwd": f"/home/u/{project}", **kw},
    )


def _call(session, event_id: str, *, minutes: int = 0, **kw):
    make_side_call(session, event_id=event_id, ts=_T0 + timedelta(minutes=minutes), **kw)


def _projects(session) -> dict[str, str | None]:
    return {e.event_id: e.project for e in session.exec(select(UsageEvent)).all()}


def test_it_is_registered():
    assert isinstance(BY_ID[_KEY], SideCallProjectLabelsCheck)


def test_detect_plan_and_apply(session):
    _located(session, "1", "repo")
    _call(session, "a", minutes=1)
    check = SideCallProjectLabelsCheck()

    report = check.detect(session)
    assert report.total_count == 1
    assert report.groups[0].key == _KEY
    assert report.groups[0].samples[0].detail == {"to": "repo", "rows": 1}
    assert check.plan(session, _KEY, {}).counts == {"rows_to_relabel": 1, "sessions": 1}
    assert _projects(session)["otel|a"] is None

    result, hooks = check.apply(session, _KEY, {})

    assert result.counts == {"rows_relabeled": 1, "sessions": 1}
    assert hooks == []
    assert _projects(session)["otel|a"] == "repo"
    assert check.detect(session).groups == []


def test_a_call_follows_the_session_through_time(session):
    _located(session, "1", "a", minutes=10)
    _located(session, "2", "b", minutes=20)
    for name, minutes in (("before", 0), ("at-a", 10), ("in-a", 15), ("in-b", 25)):
        _call(session, name, minutes=minutes)

    SideCallProjectLabelsCheck().apply(session, _KEY, {})

    projects = _projects(session)
    assert projects["otel|before"] == "a"
    assert projects["otel|at-a"] == "a"
    assert projects["otel|in-a"] == "a"
    assert projects["otel|in-b"] == "b"


def test_a_session_without_a_located_event_is_not_a_finding(session):
    _call(session, "a")
    _call(session, "b", project="stray")
    _located(session, "1", "other", session_id="s2")
    _located(session, "2", "other-account", account_id="someone-else")

    assert SideCallProjectLabelsCheck().detect(session).groups == []


def test_other_unlabelled_events_are_left_alone(session):
    _located(session, "1", "repo")
    make_event(session, event_id="cloud", provider_id="anthropic", session_id="s1")

    assert SideCallProjectLabelsCheck().detect(session).groups == []


def test_an_unknown_group_key_is_refused(session):
    _located(session, "1", "repo")
    _call(session, "a")
    check = SideCallProjectLabelsCheck()

    assert check.plan(session, "other", {}).counts == {"rows_to_relabel": 0}
    result, _ = check.apply(session, "other", {})

    assert result.counts == {"rows_relabeled": 0}
    assert _projects(session)["otel|a"] is None
