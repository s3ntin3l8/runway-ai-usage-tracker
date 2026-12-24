"""The ingestor labels Claude Code side calls from the session they ran in."""

from __future__ import annotations

import pytest
from sqlmodel import Session, SQLModel, create_engine, select
from sqlmodel.pool import StaticPool

from app.core.db import SQLITE_CONNECT_ARGS, configure_sqlite_engine
from app.models.db import UsageEvent
from app.models.schemas import UsageEventPush
from app.services.event_ingestor import EventIngestor


@pytest.fixture
def session():
    engine = create_engine("sqlite://", connect_args=SQLITE_CONNECT_ARGS, poolclass=StaticPool)
    configure_sqlite_engine(engine)
    SQLModel.metadata.create_all(engine)
    with Session(engine) as s:
        yield s


def _push(event_id: str, *, minute: int = 0, **kw) -> UsageEventPush:
    base = {
        "provider_id": "anthropic",
        "account_id": "user@x.com",
        "event_id": event_id,
        "session_id": "s1",
        "ts": f"2026-12-01T10:{minute:02d}:00+00:00",
        "model_id": "haiku",
        "tokens_input": 1,
        "tokens_output": 1,
    }
    return UsageEventPush(**{**base, **kw})


def _transcript(event_id: str = "msg_1", **kw) -> UsageEventPush:
    return _push(event_id, **{"cwd": "/home/u/repo/.wt/x", "project_ref": "repo", **kw})


def _ingest(session, *batches) -> dict[str, str | None]:
    for batch in batches:
        EventIngestor(session).ingest(batch, sidecar_id="dev-01")
    session.expire_all()
    return {e.event_id: e.project for e in session.exec(select(UsageEvent)).all()}


@pytest.mark.parametrize(
    "batches",
    [
        [[_transcript()], [_push("otel|a")]],
        [[_push("otel|a")], [_transcript()]],
        [[_push("otel|a"), _transcript()]],
    ],
    ids=["transcript-first", "call-first", "same-batch"],
)
def test_a_side_call_takes_its_sessions_label_in_any_order(session, batches):
    assert _ingest(session, *batches)["otel|a"] == "repo"


def test_a_side_call_without_a_known_session_stays_unlabelled(session):
    projects = _ingest(
        session,
        [_transcript(session_id="other"), _push("otel|a"), _push("otel|b", session_id=None)],
    )

    assert projects["otel|a"] is None
    assert projects["otel|b"] is None


def test_only_side_calls_inherit(session):
    """Other events without a directory have rules of their own (cloud sessions)."""
    assert _ingest(session, [_transcript(), _push("cloud:abc:m:1")])["cloud:abc:m:1"] is None


def test_a_replay_keeps_the_label(session):
    batch = [_transcript(), _push("otel|a")]
    assert _ingest(session, batch, batch)["otel|a"] == "repo"


def test_a_side_call_moved_to_another_account_is_labelled_there(session):
    """Re-attribution refreshes the row from the push, which has no label."""
    projects = _ingest(
        session,
        [_transcript(), _push("otel|a")],
        [_push("otel|a", account_id="new@x.com")],
        [_transcript(account_id="new@x.com")],
    )

    assert projects["otel|a"] == "repo"


def test_inheriting_moves_no_project_ref(session):
    _ingest(session, [_transcript(), _push("otel|a")])

    row = session.exec(select(UsageEvent).where(UsageEvent.event_id == "otel|a")).one()
    assert row.project_ref is None
    assert row.cwd is None
