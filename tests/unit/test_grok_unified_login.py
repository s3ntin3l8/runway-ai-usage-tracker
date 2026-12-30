"""The sidecar's handling of a unified (Cursor-issued) Grok login."""

from __future__ import annotations

import base64
import json
import logging
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlmodel import Session, SQLModel, create_engine, select
from sqlmodel.pool import StaticPool

from app.models.db import PendingUsageEvent, UsageEvent
from app.models.schemas import UsageEventPush
from app.services.collectors import xai_cursor
from app.services.event_ingestor import EventIngestor
from scripts.sidecar_pkg import grok_login, xai_renewer
from scripts.sidecar_pkg.xai_renewer import XaiRenewer
from tests.unit._sidecar_helpers import (
    REPO_ROOT,
    isolate_host_credentials,  # noqa: F401 — fixture
)

if str(REPO_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))
import sidecar

USER_ID = "user-9999"


def _jwt(claims: dict) -> str:
    def part(obj: dict) -> str:
        return base64.urlsafe_b64encode(json.dumps(obj).encode()).decode().rstrip("=")

    return f"{part({'alg': 'none'})}.{part(claims)}.sig"


def _cursor_token(exp: float | None = None) -> str:
    return _jwt(
        {
            "iss": "https://authentication.cursor.sh",
            "sub": USER_ID,
            "exp": int(exp or time.time() + 86400),
        }
    )


def _xai_token() -> str:
    return _jwt({"iss": "https://auth.x.ai", "sub": "xai-sub", "exp": int(time.time() + 3600)})


def _cursor_entry(exp: float | None = None) -> dict:
    return {
        "key": _cursor_token(exp),
        "refresh_token": "cursor-refresh",
        "user_id": USER_ID,
        "email": None,
        "api_origin": "https://elsewhere.example",
    }


def _xai_entry() -> dict:
    return {"key": _xai_token(), "refresh_token": "xai-refresh", "email": "bob@example.com"}


@pytest.fixture
def auth(tmp_path, monkeypatch):
    path = tmp_path / ".grok" / "auth.json"
    path.parent.mkdir()
    monkeypatch.setenv("GROK_HOME", str(path.parent))
    monkeypatch.delenv("GROK_OAUTH_TOKEN", raising=False)
    monkeypatch.setattr(sidecar, "expand_file_rule_paths", lambda _paths: [path])

    def write(*, cursor: dict | None = None, xai: dict | None = None) -> Path:
        data = {}
        if cursor:
            data["cursor::session"] = cursor
        if xai:
            data["https://auth.x.ai::client"] = xai
        path.write_text(json.dumps(data))
        return path

    return write


def _collect(hints: dict | None = None):
    results, blocked = sidecar.GenericCollector.collect_provider(
        "xai", sidecar.__REGISTRY__["providers"]["xai"], account_label_hints=hints
    )
    return [card for card in results if card.get("remaining") == "Token"], blocked


@pytest.fixture(name="session")
def session_fixture():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


def test_the_issuer_matches_the_servers():
    assert grok_login.CURSOR_ISSUER == xai_cursor.CURSOR_ISSUER


def test_only_the_unified_login_is_sent_without_account_or_refresh_token(auth, caplog):
    entry = _cursor_entry()
    path = auth(cursor=entry)

    with caplog.at_level(logging.DEBUG):
        cards, blocked = _collect()

    (card,) = cards
    assert card["account_id"] is None
    assert card["metadata"]["identity_pending"] is True
    assert card["metadata"]["xai_access"] == entry["key"]
    assert "xai_refresh" not in card["metadata"]
    assert "cursor-refresh" not in json.dumps(card)
    assert USER_ID not in json.dumps(card)
    origin = card["metadata"]["credential_origin"]
    assert origin.startswith(f"file:{path.resolve()}#")
    assert blocked == [
        {"provider_id": "xai", "credential_origin": origin, "reason": "identity_pending"}
    ]
    assert sidecar._grok_account_identity() is None
    assert sidecar._LEGACY_EVENT_ACCOUNT_DISCOVERY["xai"]() == "default"
    assert grok_login.unresolved_unified_origin() == origin
    assert entry["key"] not in caplog.text and USER_ID not in caplog.text


def test_a_provider_wide_hint_does_not_name_the_unified_login(auth):
    auth(cursor=_cursor_entry())

    cards, _ = _collect({"xai": {"provider:xai": "other@example.com"}})

    assert cards[0]["account_id"] is None
    assert cards[0]["metadata"]["identity_pending"] is True


def test_the_verified_hint_names_the_card(auth):
    auth(cursor=_cursor_entry())
    origin = grok_login.unresolved_unified_origin()

    cards, blocked = _collect({"xai": {origin: "bob@example.com"}})

    assert cards[0]["account_id"] == "bob@example.com"
    assert blocked == []


def test_a_valid_unified_login_wins_over_the_xai_entry(auth):
    entry = _cursor_entry()
    auth(cursor=entry, xai=_xai_entry())

    cards, _ = _collect()

    assert cards[0]["metadata"]["xai_access"] == entry["key"]
    # The event identity makes the same choice: not the xAI entry's email.
    assert sidecar._grok_account_identity() is None


def test_an_expired_unified_login_leaves_the_xai_entry_in_use(auth):
    xai = _xai_entry()
    auth(cursor=_cursor_entry(time.time() - 60), xai=xai)

    cards, _ = _collect()

    assert cards[0]["account_id"] == "bob@example.com"
    assert cards[0]["metadata"]["xai_access"] == xai["key"]
    assert cards[0]["metadata"]["xai_refresh"] == "xai-refresh"
    assert sidecar._grok_account_identity() == "bob@example.com"
    assert grok_login.unresolved_unified_origin() is None


def test_an_expired_unified_login_alone_is_still_reported(auth, caplog):
    entry = _cursor_entry(time.time() - 60)
    auth(cursor=entry)

    cards, _ = _collect()

    assert cards[0]["metadata"]["xai_access"] == entry["key"]
    assert "grok login" in caplog.text


def test_neither_entry_sends_nothing(auth):
    auth()

    assert _collect() == ([], [])
    assert sidecar._grok_account_identity() is None
    assert grok_login.unresolved_unified_origin() is None


@pytest.mark.parametrize(
    "expires_at, expired",
    [("2020-01-01T00:00:00Z", True), (9999999999, False), (None, False), ("soon", False)],
)
def test_expires_at_is_used_when_the_token_carries_no_expiry(expires_at, expired):
    data = {
        "cursor::session": {"key": "opaque", "expires_at": expires_at},
        "https://auth.x.ai::client": {"key": "xai"},
    }

    assert (grok_login.grok_login_entry(data)["key"] == "xai") is expired


def test_the_renewer_renews_the_xai_entry_and_leaves_the_unified_one(auth, monkeypatch):
    unified = _cursor_entry(time.time() - 60)
    expired = {**_xai_entry(), "key": _jwt({"exp": int(time.time() - 60)})}
    path = auth(cursor=unified, xai=expired)
    used: list[str] = []

    def refresh(token):
        used.append(token)
        return {"access_token": _xai_token()}

    monkeypatch.setattr(xai_renewer, "request_refresh", refresh)

    assert XaiRenewer([(path, "grok")]).renew() is True
    data = json.loads(path.read_text())
    assert used == ["xai-refresh"]
    assert data["cursor::session"] == unified
    assert data["https://auth.x.ai::client"]["key"] != expired["key"]


def test_the_renewer_ignores_a_file_with_only_the_unified_login(auth):
    path = auth(cursor=_cursor_entry(time.time() - 60))

    assert XaiRenewer([(path, "grok")]).due() is False


def test_a_new_unified_fingerprint_never_inherits_an_account(session):
    """A new user id is another person, so the rotation carry does not apply."""
    from app.services.credentials.tags import CredentialTagRepo

    for scheme in ("file", "path"):
        CredentialTagRepo.set_tag(
            session,
            provider_id="xai",
            credential_origin=f"{scheme}:/h/auth.json#0123456789ab",
            account_id="bob@example.com",
            sidecar_id="host",
        )

    def carried(scheme: str):
        return CredentialTagRepo.inherited_account_for_rotation(
            session,
            provider_id="xai",
            credential_origin=f"{scheme}:/h/auth.json#abcdef012345",
            sidecar_id="host",
        )

    assert carried("file") is None
    assert carried("path") == "bob@example.com"


def _write_turn(home: Path, name: str, age: timedelta) -> None:
    log = home / ".grok" / "sessions" / "%2Fp" / name / "updates.jsonl"
    log.parent.mkdir(parents=True)
    update = {
        "sessionUpdate": "turn_completed",
        "prompt_id": name,
        "usage": {"inputTokens": 10, "outputTokens": 5},
    }
    log.write_text(
        json.dumps(
            {
                "timestamp": (datetime.now(UTC) - age).isoformat(),
                "params": {"sessionId": name, "update": update},
            }
        )
    )


def test_events_are_held_until_the_login_is_verified_then_follow_it(
    auth, tmp_path, monkeypatch, session
):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("RUNWAY_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.delenv("RUNWAY_API_URL", raising=False)
    hints: dict = {}
    monkeypatch.setattr(sidecar, "_get_credential_cache", lambda: _Hints(hints))

    def cycle() -> list[dict]:
        result = sidecar.run_collection({}, providers=["xai"])
        pushes = [UsageEventPush(**event) for event in result.events]
        EventIngestor(session).ingest(pushes, sidecar_id="laptop")
        for push in pushes:
            ts = datetime.fromisoformat(push.ts.replace("Z", "+00:00"))
            result.watermark.advance("xai", push.account_id, ts, persist=False)
        result.watermark.commit()
        return result.events

    def stored() -> dict[str, str]:
        return {e.session_id: e.account_id for e in session.exec(select(UsageEvent))}

    # A turn under the older xAI login.
    auth(xai=_xai_entry())
    _write_turn(tmp_path, "old", timedelta(days=2))
    cycle()
    assert stored() == {"old": "bob@example.com"}

    auth(cursor=_cursor_entry())
    origin = grok_login.unresolved_unified_origin()
    _write_turn(tmp_path, "new", timedelta(hours=1))
    events = cycle()
    assert {event["account_id"] for event in events} == {"default"}
    assert {event["credential_origin"] for event in events} == {origin}
    assert stored() == {"old": "bob@example.com"}
    assert {e.session_id for e in session.exec(select(PendingUsageEvent))} == {"new"}

    hints["xai"] = {origin: "carol@example.com", "provider:xai": "other@example.com"}
    cycle()

    assert stored() == {"old": "bob@example.com", "new": "carol@example.com"}
    assert session.exec(select(PendingUsageEvent)).all() == []


def test_events_stay_pending_despite_a_provider_wide_hint(auth, tmp_path, monkeypatch, session):
    """Neither a ``provider:xai`` hint nor the server's account list names this login."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("RUNWAY_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.delenv("RUNWAY_API_URL", raising=False)
    hints = {"xai": {"provider:xai": "bob@example.com"}}
    accounts = {"xai": ["default", "bob@example.com"]}
    monkeypatch.setattr(sidecar, "_get_credential_cache", lambda: _Hints(hints, accounts))
    auth(cursor=_cursor_entry())
    origin = grok_login.unresolved_unified_origin()
    _write_turn(tmp_path, "new", timedelta(hours=1))

    events = sidecar.run_collection({}, providers=["xai"]).events
    EventIngestor(session).ingest([UsageEventPush(**e) for e in events], sidecar_id="laptop")

    assert {(e["account_id"], e["credential_origin"]) for e in events} == {("default", origin)}
    assert session.exec(select(UsageEvent)).all() == []
    assert {e.session_id for e in session.exec(select(PendingUsageEvent))} == {"new"}


class _Hints:
    """The sidecar's identity-hint cache, already fresh."""

    def __init__(self, hints: dict, accounts: dict | None = None):
        self._hints = hints
        self._accounts = accounts or {}

    def is_fresh(self):
        return True

    def provider_accounts(self):
        return self._accounts

    def provider_tag_hints(self):
        return self._hints
