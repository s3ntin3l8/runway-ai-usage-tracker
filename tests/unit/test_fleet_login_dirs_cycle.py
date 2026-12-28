"""A whole collection cycle with custom login directories: names, identity, side calls."""

import base64
import datetime
import json
from pathlib import Path

import pytest

from app.core.login_dirs import clean_login_dirs
from app.models.schemas_ingest import UsageEventPush
from scripts import sidecar
from scripts.sidecar_pkg import otel_receiver
from scripts.sidecar_pkg.provider_events import _route_side_calls


@pytest.fixture(autouse=True)
def isolated_host(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("RUNWAY_CONFIG_DIR", str(tmp_path / "config"))
    for name in ("CLAUDE_CONFIG_DIR", "CODEX_HOME", "RUNWAY_API_URL", "RUNWAY_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(sidecar.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(sidecar, "_LOGIN_DIR_REMOTE", clean_login_dirs({}))
    monkeypatch.setattr(sidecar.local_paths, "LOGIN_DIR_EXTRAS", {})
    monkeypatch.setattr(sidecar, "get_platform_config_dir", lambda name: tmp_path / "os" / name)
    monkeypatch.setattr(sidecar.GenericCollector, "collect_provider", lambda *a, **kw: ([], []))
    monkeypatch.setattr(sidecar, "_post_credential_manifest", lambda **kw: None)


@pytest.fixture
def receiver(monkeypatch):
    instance = otel_receiver.OtelReceiver(port=0)
    monkeypatch.setattr(otel_receiver, "_receiver", instance)
    return instance


def _claude_root(root: Path, email: str | None, session_id: str) -> None:
    (root / "projects" / "p").mkdir(parents=True)
    if email:
        (root / ".claude.json").write_text(json.dumps({"oauthAccount": {"emailAddress": email}}))
    lines = [
        {
            "type": "assistant",
            "sessionId": session_id,
            "timestamp": datetime.datetime.now(datetime.UTC).isoformat(),
            "message": {
                "id": f"msg-{session_id}",
                "model": "claude-sonnet-4",
                "usage": {"input_tokens": 7},
            },
        },
        {"type": "ai-title", "sessionId": session_id, "aiTitle": f"title {session_id}"},
    ]
    (root / "projects" / "p" / f"{session_id}.jsonl").write_text(
        "".join(json.dumps(line) + "\n" for line in lines)
    )


def _side_call(receiver: otel_receiver.OtelReceiver, session_id: str) -> None:
    parsed = otel_receiver.ParseResult()
    parsed.events.append(
        UsageEventPush(
            provider_id="anthropic",
            account_id="default",
            event_id=f"{otel_receiver.EVENT_ID_PREFIX}{session_id}",
            session_id=session_id,
            ts=datetime.datetime.now(datetime.UTC).isoformat(),
            model_id="claude-haiku-4",
        )
    )
    receiver.accept(parsed)


def _side_call_owners(result) -> dict[str, tuple[str, str]]:
    return {
        e["session_id"]: (e["account_id"], e["account_source"])
        for e in result.events
        if e["event_id"].startswith(otel_receiver.EVENT_ID_PREFIX)
    }


def _collect(provider_id: str):
    return sidecar.run_collection({"providers": [provider_id]}, [provider_id])


def test_claude_custom_directory_sends_names_identity_and_side_calls(
    tmp_path, monkeypatch, receiver
):
    root = tmp_path / "work"
    _claude_root(root, "work@example.com", "s-work")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(root))
    _side_call(receiver, "s-work")
    _side_call(receiver, "s-without-transcript")

    result = _collect("anthropic")

    assert [n["name"] for n in result.session_names] == ["title s-work"]
    assert sidecar._IDENTITY_REPORT["anthropic"] == {
        "account_id": "work@example.com",
        "source": "local",
    }
    assert receiver.pending() == 0
    assert _side_call_owners(result) == {
        "s-work": ("work@example.com", "local"),
        "s-without-transcript": ("work@example.com", "local"),
    }


def test_side_calls_follow_their_transcript_when_directories_differ(
    tmp_path, monkeypatch, receiver
):
    _claude_root(tmp_path / ".claude", None, "s-unnamed")
    (tmp_path / ".claude.json").write_text(
        json.dumps({"oauthAccount": {"emailAddress": "personal@example.com"}})
    )
    _claude_root(tmp_path / "work", "work@example.com", "s-work")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "work"))
    for session_id in ("s-unnamed", "s-work", "s-elsewhere"):
        _side_call(receiver, session_id)

    result = _collect("anthropic")

    assert receiver.pending() == 0
    assert _side_call_owners(result) == {
        "s-unnamed": ("personal@example.com", "local"),
        "s-work": ("work@example.com", "local"),
        "s-elsewhere": ("default", "default"),
    }
    assert sidecar._IDENTITY_REPORT["anthropic"]["account_id"] == "work@example.com"


def test_side_call_of_a_transcript_under_two_accounts_is_not_guessed():
    directories = [("a@example.com", "local", {"s"}), ("b@example.com", "local", {"s", "t"})]

    assert _route_side_calls(directories) == (
        "default",
        "default",
        {"t": ("b@example.com", "local")},
    )


def test_codex_custom_home_sends_names_and_identity(tmp_path, monkeypatch):
    root = tmp_path / "work-codex"
    sessions = root / "sessions"
    sessions.mkdir(parents=True)
    claims = base64.urlsafe_b64encode(json.dumps({"email": "work@example.com"}).encode())
    (root / "auth.json").write_text(
        json.dumps({"tokens": {"id_token": f"header.{claims.decode().rstrip('=')}.signature"}})
    )
    thread_id = "0199aaaa-bbbb-cccc-dddd-eeeeffff0000"
    stem = f"rollout-2026-01-01T00-00-00-{thread_id}"
    fixture = Path(__file__).parents[1] / "fixtures" / "chatgpt-sample.jsonl"
    (sessions / f"{stem}.jsonl").write_text(fixture.read_text(encoding="utf-8"))
    (root / "session_index.jsonl").write_text(
        json.dumps({"id": thread_id, "thread_name": "codex title"}) + "\n"
    )
    monkeypatch.setenv("CODEX_HOME", str(root))

    result = _collect("chatgpt")

    assert [(n["session_id"], n["name"]) for n in result.session_names] == [(stem, "codex title")]
    assert sidecar._IDENTITY_REPORT["chatgpt"] == {
        "account_id": "work@example.com",
        "source": "local",
    }
