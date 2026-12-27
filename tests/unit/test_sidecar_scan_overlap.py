"""A turn written during a Codex/Gemini scan is collected by the next cycle (#1678)."""

from __future__ import annotations

import builtins
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

import scripts.sidecar as sidecar
from scripts.sidecar_pkg.event_extractors import chatgpt, gemini
from scripts.sidecar_pkg.event_watermark import EventWatermark, is_foreign_event
from tests.unit._sidecar_helpers import isolate_host_credentials  # noqa: F401 — fixture


def _codex_turn(ts: datetime) -> str:
    usage = {"input_tokens": 10, "output_tokens": 5}
    payload = {"type": "token_count", "info": {"last_token_usage": usage}}
    return json.dumps({"type": "event_msg", "timestamp": ts.isoformat(), "payload": payload}) + "\n"


def _gemini_turn(ts: datetime) -> str:
    record = {
        "type": "gemini",
        "id": f"msg-{ts.isoformat()}",
        "timestamp": ts.isoformat(),
        "tokens": {"input": 10, "output": 5},
    }
    return json.dumps(record) + "\n"


@pytest.mark.parametrize(
    ("provider", "module", "finder", "turn"),
    [
        ("chatgpt", chatgpt, "_discover_codex_log_paths", _codex_turn),
        ("gemini", gemini, "_discover_gemini_log_paths", _gemini_turn),
    ],
)
def test_turn_appended_during_scan_arrives_in_second_cycle(
    monkeypatch, tmp_path, provider, module, finder, turn
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    # The offline queue lives here; a file another test left would be flushed first (#1815).
    monkeypatch.setenv("RUNWAY_CONFIG_DIR", str(tmp_path / "config"))
    now = datetime.now(UTC)
    old, late, newer = now - timedelta(hours=1), now, now + timedelta(seconds=1)
    first, second = tmp_path / "session-a.jsonl", tmp_path / "session-b.jsonl"
    first.write_text(turn(old))
    second.write_text(turn(newer))

    appended = False

    def _open_and_append(path: Any, *args: Any, **kwargs: Any) -> Any:
        nonlocal appended
        if Path(path) == second and not appended:
            appended = True
            with builtins.open(first, "a") as handle:
                handle.write(turn(late))
        return builtins.open(path, *args, **kwargs)

    monkeypatch.setattr(module, "open", _open_and_append, raising=False)
    monkeypatch.setattr(sidecar, finder, lambda: [first, second])
    monkeypatch.setattr(sidecar, "_LEGACY_EVENT_ACCOUNT_DISCOVERY", {provider: lambda: "default"})
    monkeypatch.setattr(sidecar.GenericCollector, "collect_provider", lambda *a, **kw: ([], []))
    monkeypatch.setattr(sidecar, "_post_credential_manifest", lambda **kw: None)
    sent: list[list[str]] = []

    def _post(url: str, payload: dict[str, Any], *args: Any, **kwargs: Any) -> tuple:
        sent.append(sorted(event["ts"] for event in payload["events"]))
        return True, {}, 200

    monkeypatch.setattr(sidecar, "http_post_signed_with_retry", _post)
    daemon = sidecar.DaemonRunner({"api_url": "http://x", "api_key": "k"})

    assert daemon.run_once(providers=[provider])
    assert daemon.run_once(providers=[provider])

    assert sent[0] == [old.isoformat(), newer.isoformat()]
    # The late turn arrives; history older than the margin is not sent again.
    assert sent[1] == [late.isoformat(), newer.isoformat()]


def test_scan_caps_only_scanned_providers(tmp_path) -> None:
    watermark = EventWatermark(tmp_path / "watermark.json")
    now = datetime.now(UTC)
    for provider in ("chatgpt", "xai"):
        watermark.start_scan(provider)
        watermark.advance(provider, "default", now)
    assert watermark.last_pushed("chatgpt", "default") < now - timedelta(seconds=59)
    assert watermark.last_pushed("xai", "default") == now


def test_other_clients_usage_is_foreign() -> None:
    assert is_foreign_event("gemini", "hermes")
    assert not is_foreign_event("gemini", "gemini_cli")
    assert not is_foreign_event("anthropic", "hermes")
