"""No sidecar cycle in a test reads or leaves another test's offline queue (#1815)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest

import scripts.sidecar as sidecar
from tests.fixtures.isolation import worker_paths

_NOW = "2026-10-22T20:12:31.617000+00:00"


def _event(event_id: str) -> dict[str, str]:
    return {"provider_id": "minimax", "account_id": "default", "event_id": event_id, "ts": _NOW}


def _worker_queue() -> Path:
    """The queue that every test of this worker would share without the fixture."""
    root = Path(os.environ["TEST_ISOLATION_ROOT"])
    config = worker_paths(root, os.environ.get("PYTEST_XDIST_WORKER", "").strip())[1]
    return config / "sidecar" / "queue"


@pytest.fixture
def cycle(monkeypatch):
    """Run one cycle that collects ``event_id``; return the event ids it posted."""

    def run(event_id: str, *, online: bool) -> list[str]:
        posted: list[str] = []

        def post(url: str, payload: dict[str, Any], *args: Any, **kwargs: Any) -> tuple:
            posted.extend(event["event_id"] for event in payload.get("events", []))
            return (True, {}, 200) if online else (False, "server unavailable", 503)

        result = sidecar.CollectionResult([], [_event(event_id)], 0, [])
        monkeypatch.setattr(sidecar, "run_collection", lambda *a, **kw: result)
        monkeypatch.setattr(sidecar, "http_post_signed_with_retry", post)
        sidecar.DaemonRunner({"api_url": "http://x", "api_key": "k"}).run_once()
        return posted

    return run


def test_a_payload_queued_in_one_directory_is_not_sent_from_another(cycle, monkeypatch, tmp_path):
    first, second = tmp_path / "first", tmp_path / "second"
    monkeypatch.setenv("RUNWAY_CONFIG_DIR", str(first))
    cycle("queued", online=False)
    assert list((first / "sidecar" / "queue").glob("*.jsonl"))

    monkeypatch.setenv("RUNWAY_CONFIG_DIR", str(second))
    assert cycle("other", online=True) == ["other"]

    # The payload was sendable all along: a cycle in its own directory sends it.
    monkeypatch.setenv("RUNWAY_CONFIG_DIR", str(first))
    assert sorted(cycle("later", online=True)) == ["later", "queued"]


def test_a_cycle_ignores_a_queue_file_in_the_worker_directory(cycle):
    shared = _worker_queue()
    shared.mkdir(parents=True, exist_ok=True)
    leftover = shared / "2026-10-22.jsonl"
    line = {"ts": 1, "payload": {"events": [_event("leftover")]}}
    leftover.write_text(json.dumps(line) + "\n", encoding="utf-8")
    try:
        assert cycle("mine", online=True) == ["mine"]
        assert leftover.exists()
    finally:
        leftover.unlink(missing_ok=True)


def test_a_failed_push_queues_under_the_test_directory(cycle, tmp_path):
    cycle("mine", online=False)
    assert sidecar.get_queue_dir().is_relative_to(tmp_path)
    assert list(sidecar.get_queue_dir().glob("*.jsonl"))
