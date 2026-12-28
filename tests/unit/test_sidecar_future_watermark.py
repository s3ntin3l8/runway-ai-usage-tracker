"""An event dated in the future does not stop collection until that time (#1679)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import scripts.sidecar as sidecar
from scripts.sidecar_pkg.event_watermark import EventWatermark
from tests.unit._sidecar_helpers import isolate_host_credentials  # noqa: F401 — fixture


def _grok_turn(prompt_id: str, ts: datetime) -> str:
    update = {
        "sessionUpdate": "turn_completed",
        "prompt_id": prompt_id,
        "usage": {"inputTokens": 10, "outputTokens": 5},
    }
    envelope = {"timestamp": ts.isoformat(), "params": {"sessionId": "s1", "update": update}}
    return json.dumps(envelope) + "\n"


def test_normal_event_is_sent_after_a_future_one(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    log = tmp_path / "updates.jsonl"
    log.write_text(_grok_turn("future", datetime.now(UTC) + timedelta(days=2)))
    monkeypatch.setattr(sidecar, "_discover_grok_updates_paths", lambda: [log])
    monkeypatch.setattr(sidecar, "_LEGACY_EVENT_ACCOUNT_DISCOVERY", {"xai": lambda: "default"})
    monkeypatch.setattr(sidecar.GenericCollector, "collect_provider", lambda *a, **kw: ([], []))
    monkeypatch.setattr(sidecar, "_post_credential_manifest", lambda **kw: None)
    sent: list[list[str]] = []

    def _post(url: str, payload: dict[str, Any], *args: Any, **kwargs: Any) -> tuple:
        sent.append(sorted(event["event_id"].split("|")[3] for event in payload["events"]))
        return True, {}, 200

    monkeypatch.setattr(sidecar, "http_post_signed_with_retry", _post)
    daemon = sidecar.DaemonRunner({"api_url": "http://x", "api_key": "k"})

    assert daemon.run_once(providers=["xai"])
    with log.open("a") as handle:
        handle.write(_grok_turn("normal", datetime.now(UTC)))
    assert daemon.run_once(providers=["xai"])

    assert sent[0] == ["future"]
    assert "normal" in sent[1]


def test_future_time_is_not_stored(tmp_path: Path) -> None:
    before = datetime.now(UTC)
    watermark = EventWatermark(tmp_path / "wm.json")
    watermark.advance("xai", "default", before + timedelta(days=2))

    stored = EventWatermark(tmp_path / "wm.json").last_pushed("xai", "default")
    assert stored is not None
    assert before <= stored <= datetime.now(UTC)


def test_stored_future_time_is_reset_once_on_load(tmp_path: Path) -> None:
    path = tmp_path / "wm.json"
    future = datetime.now(UTC) + timedelta(days=2)
    path.write_text(json.dumps({"last_pushed_ts": {"xai|default": future.isoformat()}}))

    before = datetime.now(UTC)
    first = EventWatermark(path).last_pushed("xai", "default")

    assert first is not None
    assert before <= first <= datetime.now(UTC)
    # Saved, so later loads do not move it to their own start.
    assert EventWatermark(path).last_pushed("xai", "default") == first


def test_future_time_after_a_backward_clock_step_is_not_stored(tmp_path: Path) -> None:
    watermark = EventWatermark(tmp_path / "wm.json")
    # The host clock stepped back an hour after the watermark was opened.
    watermark._opened = datetime.now(UTC) + timedelta(hours=1)

    watermark.advance("xai", "default", datetime.now(UTC) + timedelta(days=2))

    stored = watermark.last_pushed("xai", "default")
    assert stored is not None
    assert stored <= datetime.now(UTC)
