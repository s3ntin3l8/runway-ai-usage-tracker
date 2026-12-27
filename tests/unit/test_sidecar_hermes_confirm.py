"""Hermes deltas are committed only once the server accepted or queued them (#1662).

Every test drives ``DaemonRunner.run_once`` over a real ``state.db`` and watermark
log, with a server that deduplicates on ``event_id`` like the real one.
"""

from __future__ import annotations

import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from scripts.sidecar_pkg import daemon, hermes_attempts
from tests.fixtures.hermes_fixture import make_hermes_db
from tests.unit._sidecar_helpers import (
    REPO_ROOT,
    isolate_host_credentials,  # noqa: F401 — fixture
)

if str(REPO_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))
import sidecar

OK = (True, {}, 200)
EVENTS_ERROR = (True, {"events_error": True}, 200)
DOWN = (False, "server unavailable", 503)
LOST_RESPONSE = (False, "connection reset", 0)


class Host:
    """A Hermes database, a sidecar collecting it, and the server it pushes to."""

    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, sessions: int) -> None:
        self.monkeypatch = monkeypatch
        self.db = tmp_path / "state.db"
        now = datetime.now(UTC).timestamp() - 60
        conn = make_hermes_db(str(self.db))
        conn.execute("DELETE FROM session_model_usage")
        conn.executemany(
            "INSERT INTO session_model_usage (session_id, model, billing_provider, "
            "api_call_count, input_tokens, first_seen, last_seen) "
            "VALUES (?, 'model', 'hermes', 1, 100, ?, ?)",
            [(f"s{n:04}", now + n / 1000, now + n / 1000) for n in range(sessions)],
        )
        conn.commit()
        conn.close()
        self.state = tmp_path / "hermes_watermark.jsonl"
        self.wm_path = tmp_path / "event-watermark.json"
        # What the server holds: the first row stored under an event id wins.
        self.stored: dict[str, int] = {}
        self.sent: list[list[str]] = []
        self.replies: list[tuple[Any, ...]] = []
        monkeypatch.setattr(sidecar, "get_queue_dir", lambda: tmp_path / "queue")
        monkeypatch.setattr(sidecar, "get_sidecar_dir", lambda: tmp_path)
        (tmp_path / "queue").mkdir()
        monkeypatch.setattr(sidecar, "_discover_hermes_db_paths", lambda: [self.db])
        monkeypatch.setattr(sidecar, "run_collection", self._collect)
        monkeypatch.setattr(sidecar, "http_post_signed_with_retry", self._post)
        self.runner = sidecar.DaemonRunner(
            {"api_url": "http://server", "api_key": "synthetic"}  # pragma: allowlist secret
        )

    def _collect(self, config: dict[str, Any], providers: Any = None) -> Any:
        from scripts.sidecar_pkg.event_extractors.hermes import parse_hermes_events
        from scripts.sidecar_pkg.event_watermark import EventWatermark

        watermark = EventWatermark(self.wm_path)
        extract = sidecar._make_account_extractor_hermes(parse_hermes_events, state_file=self.state)
        events = [e.model_dump(mode="json") for e in extract("local", watermark, 30)]
        result = sidecar.CollectionResult([], events, 0, [])
        result.watermark = watermark
        return result

    def _post(self, url: str, payload: dict[str, Any], *args: Any, **kwargs: Any) -> Any:
        reply = self.replies.pop(0) if self.replies else OK
        events = payload.get("events") or []
        self.sent.append([e["event_id"] for e in events])
        success, body, _ = reply
        # A lost response still reached the server.
        if reply == LOST_RESPONSE or (success and not body.get("events_error")):
            for event in events:
                self.stored.setdefault(event["event_id"], event["tokens_input"])
        return reply

    def cycle(self, *replies: tuple[Any, ...]) -> None:
        self.replies = list(replies)
        self.runner.run_once()

    def fill_queue(self) -> None:
        self.monkeypatch.setattr(sidecar, "queue_push", lambda *args, **kwargs: False)

    def grow(self, tokens: int = 7) -> None:
        import sqlite3

        conn = sqlite3.connect(self.db)
        conn.execute(
            "UPDATE session_model_usage SET input_tokens = input_tokens + ?, "
            "api_call_count = api_call_count + 1, last_seen = ? WHERE session_id = 's0000'",
            (tokens, datetime.now(UTC).timestamp()),
        )
        conn.commit()
        conn.close()

    @property
    def total(self) -> int:
        return sum(self.stored.values())


@pytest.fixture
def make_host(tmp_path, monkeypatch):
    monkeypatch.setattr(hermes_attempts, "_EMITTED", {})
    # A test that ran the daemon loop on this thread leaves the other imported copy
    # of the sidecar bound here, and the patches below would be bypassed.
    monkeypatch.setattr(daemon._thread_facade, "sidecar", sidecar, raising=False)
    return lambda sessions=1: Host(tmp_path, monkeypatch, sessions)


def test_events_error_is_re_sent_on_the_next_cycle(make_host):
    host = make_host()
    host.cycle(EVENTS_ERROR)
    host.cycle()

    assert host.sent[1] == host.sent[0]
    assert host.total == 100

    host.cycle()
    assert host.sent[2] == []


def test_the_second_of_two_batches_failing_loses_nothing(make_host):
    host = make_host(sessions=2500)
    # Batch 1 is accepted, batch 2 fails and cannot be queued, batch 3 is never sent.
    host.fill_queue()
    host.cycle(OK, DOWN)
    host.cycle()

    assert [len(batch) for batch in host.sent] == [1000, 1000, 1000, 500]
    assert not set(host.sent[0]) & {i for batch in host.sent[2:] for i in batch}
    assert host.total == 250_000


def test_a_queued_batch_is_committed_and_later_batches_are_not(make_host):
    host = make_host(sessions=1500)
    host.cycle(DOWN)
    # The queued first batch is replayed, then the second is extracted again.
    host.cycle()

    assert [len(batch) for batch in host.sent] == [1000, 1000, 500]
    assert host.total == 150_000

    host.cycle()
    assert host.sent[-1] == []


@pytest.mark.parametrize("first_reply", [DOWN, LOST_RESPONSE, EVENTS_ERROR])
def test_a_full_queue_then_growth_counts_every_token_once(make_host, first_reply):
    host = make_host()
    host.fill_queue()
    host.cycle(first_reply)
    host.grow()
    host.cycle()

    first, second = host.sent
    assert second[0] == first[0] and len(second) == 2
    assert sorted(host.stored.values()) == [7, 100]

    host.cycle()
    assert host.sent[-1] == []


def test_usage_after_several_failures_stays_split(make_host):
    host = make_host()
    host.cycle(EVENTS_ERROR)
    host.grow()
    host.cycle(EVENTS_ERROR)
    host.grow(5)
    host.cycle()

    assert sorted(host.stored.values()) == [5, 7, 100]


def test_a_restart_between_extraction_and_commit_keeps_the_delta(make_host):
    host = make_host()
    host._collect({})  # extracted, and the process dies before the push
    hermes_attempts._EMITTED.clear()
    host.grow()
    host.cycle()

    assert sorted(host.stored.values()) == [7, 100]


def test_a_delta_that_cannot_be_written_down_is_not_sent(make_host, monkeypatch):
    from scripts.sidecar_pkg.event_extractors import hermes

    host = make_host()
    with monkeypatch.context() as patch:
        patch.setattr(hermes, "_append_hermes_watermark", lambda *args: 0)
        host.cycle()
    host.cycle()

    assert host.sent[0] == []
    assert host.total == 100


def test_an_unconfirmed_delta_behind_the_event_watermark_is_still_sent(make_host):
    from scripts.sidecar_pkg.event_watermark import EventWatermark

    host = make_host()
    host.cycle(EVENTS_ERROR)
    EventWatermark(host.wm_path).advance("hermes", "local", datetime.now(UTC))
    host.cycle()

    assert host.sent[1] == host.sent[0]
    assert host.total == 100


def test_a_segment_confirmed_out_of_order_waits_for_the_one_before_it(make_host):
    host = make_host()
    host.cycle(EVENTS_ERROR)
    host.grow()
    events = host._collect({}).events

    hermes_attempts.confirm_hermes_events([events[1]["event_id"]])
    again = host._collect({}).events
    assert [e["event_id"] for e in again] == [events[0]["event_id"]]

    hermes_attempts.confirm_hermes_events([events[0]["event_id"]])
    assert host._collect({}).events == []
