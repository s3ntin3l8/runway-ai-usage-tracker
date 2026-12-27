"""A CLI login switch must not move the old account's usage to the new one (#1661)."""

from __future__ import annotations

import base64
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlmodel import Session, SQLModel, create_engine, select
from sqlmodel.pool import StaticPool

from app.models.db import ProviderConfig, UsageEvent
from app.models.schemas import UsageEventPush
from app.services.event_ingestor import EventIngestor
from scripts.sidecar_pkg.event_watermark import EventWatermark
from tests.unit._sidecar_helpers import isolate_host_credentials  # noqa: F401 — fixture

A, B = "alice@example.com", "bob@example.com"


@pytest.fixture(name="session")
def session_fixture():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


def _login(home: Path, email: str) -> None:
    claims = base64.urlsafe_b64encode(json.dumps({"email": email}).encode()).decode()
    auth = home / ".codex" / "auth.json"
    auth.parent.mkdir(parents=True, exist_ok=True)
    auth.write_text(json.dumps({"tokens": {"id_token": f"x.{claims.rstrip('=')}.x"}}))


def _turn(home: Path, name: str, age: timedelta) -> None:
    log = home / ".codex" / "sessions" / f"{name}.jsonl"
    log.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "timestamp": (datetime.now(UTC) - age).isoformat(),
        "type": "event_msg",
        "payload": {
            "type": "token_count",
            "info": {"last_token_usage": {"input_tokens": 10, "output_tokens": 1}},
        },
    }
    log.write_text(json.dumps(record) + "\n")


def _rows(session: Session) -> dict[str, str]:
    return {r.event_id.split("|")[0]: r.account_id for r in session.exec(select(UsageEvent))}


def test_codex_login_switch_and_back(
    tmp_path,
    monkeypatch,
    session,
    isolate_host_credentials,  # noqa: F811
):
    import scripts.sidecar as sidecar

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("RUNWAY_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.delenv("RUNWAY_API_URL", raising=False)
    monkeypatch.delenv("CODEX_HOME", raising=False)

    def cycle() -> None:
        result = sidecar.run_collection({}, providers=["chatgpt"])
        pushes = [UsageEventPush(**e) for e in result.events]
        EventIngestor(session).ingest(pushes, sidecar_id="laptop")
        for push in pushes:
            ts = datetime.fromisoformat(push.ts.replace("Z", "+00:00"))
            result.watermark.advance(push.provider_id, push.account_id, ts, persist=False)
        result.watermark.commit()

    _login(tmp_path, A)
    _turn(tmp_path, "old", timedelta(days=10))
    _turn(tmp_path, "recent", timedelta(hours=2))
    cycle()
    assert _rows(session) == {"old": A, "recent": A}

    # A turn made after the last collection, then ``codex login`` as B.
    _turn(tmp_path, "between", timedelta(hours=1))
    _login(tmp_path, B)
    cycle()
    _turn(tmp_path, "bobs", timedelta(minutes=30))
    cycle()
    assert _rows(session) == {"old": A, "recent": A, "between": B, "bobs": B}

    _login(tmp_path, A)
    _turn(tmp_path, "back", timedelta(minutes=5))
    cycle()
    assert _rows(session) == {"old": A, "recent": A, "between": B, "bobs": B, "back": A}


def test_new_login_starts_at_the_previous_watermark(tmp_path):
    path = tmp_path / "wm.json"
    wm = EventWatermark(path)
    boundary = datetime.now(UTC) - timedelta(days=3)

    # First login on a machine: no watermark, so the whole bootstrap window.
    wm.note_login("xai", "xai", A)
    assert wm.last_pushed("xai", A) is None
    wm.advance("xai", A, boundary)
    # Signing out is not a switch.
    wm.note_login("xai", "xai", "default")

    wm.note_login("xai", "xai", B)
    assert EventWatermark(path).last_pushed("xai", B) == boundary
    # B made nothing: the next switch still starts no earlier.
    wm.note_login("xai", "xai", "carol@example.com")
    assert wm.last_pushed("xai", "carol@example.com") == boundary


def _push(account_id: str, source: str, tokens: int = 10, **extra) -> UsageEventPush:
    return UsageEventPush(
        provider_id="anthropic",
        account_id=account_id,
        account_source=source,
        event_id="msg_1",
        ts=datetime.now(UTC).isoformat(),
        kind="message",
        model_id="sonnet-4.5",
        tokens_input=100,
        tokens_output=tokens,
        **extra,
    )


@pytest.mark.parametrize(
    ("first", "second", "expected"),
    [
        ((A, "local"), (B, "local"), A),
        ((A, "local"), (B, "tag"), B),
        ((A, "tag"), (B, "tag"), B),
        ((A, "tag"), (B, "local"), B),
        (("default", "local"), (B, "local"), B),
    ],
)
def test_server_keeps_a_local_row_on_a_second_local_login(session, first, second, expected):
    for account, source in (first, second):
        EventIngestor(session).ingest([_push(account, source)], sidecar_id="laptop")
    assert session.exec(select(UsageEvent)).one().account_id == expected


def test_streamed_turn_still_grows_on_its_own_account_after_a_switch(session):
    for account, tokens in ((A, 10), (B, 50)):
        push = _push(account, "local", tokens, source_app="claude_code", streamed_usage=True)
        EventIngestor(session).ingest([push], sidecar_id="laptop")
    row = session.exec(select(UsageEvent)).one()
    assert (row.account_id, row.tokens_output) == (A, 50)


def test_streamed_turn_is_priced_as_its_own_account_after_a_switch(session, monkeypatch):
    for account, billing_type in ((A, "subscription"), (B, "payg")):
        session.add(
            ProviderConfig(provider_id="anthropic", account_id=account, billing_type=billing_type)
        )
    priced: list[str] = []
    price = EventIngestor._price_event

    def record(self, ev, billing_type):
        priced.append(billing_type)
        price(self, ev, billing_type)

    monkeypatch.setattr(EventIngestor, "_price_event", record)
    for account, tokens in ((A, 10), (B, 50)):
        push = _push(account, "local", tokens, source_app="claude_code", streamed_usage=True)
        EventIngestor(session).ingest([push], sidecar_id="laptop")
    # A's insert, then B's replay: priced as B for the insert attempt, then
    # again as A for the row that stays with A.
    assert priced == ["subscription", "payg", "subscription"]


def _claude_turn(home: Path, name: str, age: timedelta) -> None:
    log = home / ".claude" / "projects" / "repo" / f"{name}.jsonl"
    log.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "type": "assistant",
        "timestamp": (datetime.now(UTC) - age).isoformat(),
        "message": {"id": name, "usage": {"input_tokens": 10, "output_tokens": 1}},
    }
    log.write_text(json.dumps(record) + "\n")


def test_claude_directory_login_switch_starts_at_the_switch(
    tmp_path,
    monkeypatch,
    isolate_host_credentials,  # noqa: F811
):
    import scripts.sidecar as sidecar

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    path = tmp_path / "wm.json"

    def cycle(email: str) -> dict[str, str]:
        login = {"oauthAccount": {"emailAddress": email}}
        (tmp_path / ".claude.json").write_text(json.dumps(login))
        wm = EventWatermark(path)
        events: list[dict] = []
        sidecar._extract_directory_events("anthropic", wm, 90, {}, events, [])
        for event in events:
            ts = datetime.fromisoformat(event["ts"])
            wm.advance("anthropic", event["account_id"], ts, persist=False)
        wm.commit()
        return {e["event_id"]: e["account_id"] for e in events}

    _claude_turn(tmp_path, "old", timedelta(days=10))
    _claude_turn(tmp_path, "recent", timedelta(hours=2))
    assert cycle(A) == {"old": A, "recent": A}

    _claude_turn(tmp_path, "between", timedelta(hours=1))
    # B has no cursor for A's transcripts, so only the switch boundary holds them back.
    assert cycle(B) == {"between": B}
