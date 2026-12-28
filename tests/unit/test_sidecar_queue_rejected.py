"""Queued payloads the server permanently rejects are set aside, not re-posted (#1725)."""

from __future__ import annotations

import json
import os
import stat

import pytest

from scripts import sidecar
from scripts.sidecar_pkg import offline_queue

_DEAD_LETTER = "rejected.dead-letter"


@pytest.fixture
def queue(monkeypatch, tmp_path):
    monkeypatch.setattr(sidecar, "get_queue_dir", lambda: tmp_path)
    monkeypatch.setattr(sidecar, "ensure_dirs", lambda: None)
    return tmp_path


def _server(monkeypatch, code: int) -> list[dict]:
    """Answer every post with *code*; return the payloads posted."""
    posted: list[dict] = []

    def post(url, payload, api_key, **kwargs):
        posted.append(payload)
        return False, {"detail": "no"}, code

    monkeypatch.setattr(sidecar, "http_post_signed_with_retry", post)
    return posted


def _write(queue, *payloads: dict) -> None:
    (queue / "2026-01-01.jsonl").write_text(
        "".join(json.dumps({"ts": 1, "payload": p}) + "\n" for p in payloads)
    )


def _dead_letters(queue) -> list[dict]:
    return [json.loads(x)["payload"] for x in (queue / _DEAD_LETTER).read_text().splitlines()]


@pytest.mark.parametrize("code", [413, 422])
def test_rejected_entries_are_moved_once_and_not_sent_again(queue, monkeypatch, caplog, code):
    payloads = [{"metrics": [{"a": n}]} for n in range(3)]
    _write(queue, *payloads)
    posted = _server(monkeypatch, code)

    assert sidecar.queue_flush("http://x", "k") == 0
    assert posted == payloads
    posted.clear()
    assert sidecar.queue_flush("http://x", "k") == 0
    assert posted == []  # the second flush sent nothing

    assert not list(queue.glob("*.jsonl"))
    assert _dead_letters(queue) == payloads
    assert caplog.text.count("Server rejected a queued payload") == len(payloads)
    if os.name != "nt":
        assert stat.S_IMODE((queue / _DEAD_LETTER).stat().st_mode) == 0o600


@pytest.mark.parametrize("code", [0, 400, 401, 403, 408, 429, 500, 503])
def test_other_failures_stay_queued(queue, monkeypatch, code):
    _write(queue, {"metrics": [{"a": 1}]})
    posted = _server(monkeypatch, code)

    sidecar.queue_flush("http://x", "k")
    sidecar.queue_flush("http://x", "k")

    assert len(posted) == 2
    assert (queue / "2026-01-01.jsonl").exists()
    assert not (queue / _DEAD_LETTER).exists()


def test_dead_letter_drops_the_oldest_entries_at_its_cap(queue, monkeypatch):
    payloads = [{"metrics": [{"a": n, "pad": "x" * 100}]} for n in range(5)]
    _write(queue, *payloads)
    _server(monkeypatch, 422)
    monkeypatch.setattr(offline_queue, "_DEAD_LETTER_MAX_BYTES", 350)

    sidecar.queue_flush("http://x", "k")

    assert (queue / _DEAD_LETTER).stat().st_size <= 350
    assert _dead_letters(queue) == payloads[-2:]


def test_entry_larger_than_the_cap_is_discarded(queue, monkeypatch, caplog):
    _write(queue, {"metrics": [{"pad": "x" * 100}]})
    _server(monkeypatch, 413)
    monkeypatch.setattr(offline_queue, "_DEAD_LETTER_MAX_BYTES", 50)

    sidecar.queue_flush("http://x", "k")

    assert not list(queue.glob("*.jsonl"))
    assert not (queue / _DEAD_LETTER).exists()
    assert "discarded" in caplog.text


def test_entry_stays_queued_when_the_dead_letter_cannot_be_written(queue, monkeypatch):
    _write(queue, {"metrics": [{"a": 1}]})
    _server(monkeypatch, 422)
    # A directory in the way makes the dead-letter write fail.
    (queue / _DEAD_LETTER).mkdir()

    sidecar.queue_flush("http://x", "k")

    assert (queue / "2026-01-01.jsonl").read_text()
    assert not list(queue.glob("*.tmp"))


def test_rejected_and_transient_entries_in_one_file_are_separated(queue, monkeypatch):
    rejected = {"metrics": [{"a": 1}]}
    transient = {"metrics": [{"a": 2}]}
    _write(queue, rejected, transient)

    def post(url, payload, api_key, **kwargs):
        return False, {"detail": "no"}, 422 if payload == rejected else 503

    monkeypatch.setattr(sidecar, "http_post_signed_with_retry", post)

    sidecar.queue_flush("http://x", "k")

    assert _dead_letters(queue) == [rejected]
    retained = (queue / "2026-01-01.jsonl").read_text().splitlines()
    assert [json.loads(x)["payload"] for x in retained] == [transient]


def test_dead_letter_is_written_without_credentials(queue, monkeypatch):
    token = "oauth-value-that-must-not-be-stored"
    token_card = {
        "service_name": "s",
        "remaining": "Token",
        "unit": "oauth",
        "metadata": {"oauth_token": token},
    }
    quota_card = {"service_name": "s", "remaining": "80%"}
    _write(queue, {"metrics": [token_card, quota_card]})
    _server(monkeypatch, 422)

    sidecar.queue_flush("http://x", "k")

    text = (queue / _DEAD_LETTER).read_text()
    assert token not in text
    assert "80%" in text
