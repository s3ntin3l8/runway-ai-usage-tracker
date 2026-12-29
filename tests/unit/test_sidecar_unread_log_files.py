"""A log file that cannot be read for a moment does not lose its turns (#1912)."""

from __future__ import annotations

import base64
import builtins
import json
import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

import scripts.sidecar as sidecar
from scripts.sidecar_pkg.event_extractors.chatgpt import parse_chatgpt_events
from scripts.sidecar_pkg.event_watermark import EventWatermark
from tests.unit._sidecar_helpers import isolate_host_credentials  # noqa: F401 — fixture


def _codex_turn(name: str, ts: datetime) -> str:
    usage = {"input_tokens": 10, "output_tokens": 5}
    record = {
        "type": "event_msg",
        "timestamp": ts.isoformat(),
        "payload": {"type": "token_count", "info": {"last_token_usage": usage}},
    }
    return json.dumps(record) + "\n"


def _gemini_turn(name: str, ts: datetime) -> str:
    record = {
        "type": "gemini",
        "id": name,
        "timestamp": ts.isoformat(),
        "tokens": {"input": 10, "output": 5},
    }
    return json.dumps(record) + "\n"


PROVIDERS = {
    "chatgpt": ("_discover_codex_log_paths", _codex_turn),
    "gemini": ("_discover_gemini_log_paths", _gemini_turn),
}


class Host:
    """A sidecar with a fake server and log files that can be locked."""

    def __init__(self, monkeypatch, tmp_path: Path, provider: str) -> None:
        finder, self.turn = PROVIDERS[provider]
        self.provider = provider
        self.account = "default"
        self.logs = tmp_path / "logs"
        self.logs.mkdir()
        self.locked: set[Path] = set()
        self.accept = True
        self.sent: list[list[str]] = []
        self.accounts: list[str] = []
        monkeypatch.setenv("HOME", str(tmp_path))
        monkeypatch.setenv("USERPROFILE", str(tmp_path))
        monkeypatch.setenv("RUNWAY_CONFIG_DIR", str(tmp_path / "config"))
        monkeypatch.setattr(sidecar, finder, lambda: sorted(self.logs.glob("*.jsonl")))
        monkeypatch.setattr(
            sidecar, "_LEGACY_EVENT_ACCOUNT_DISCOVERY", {provider: lambda: self.account}
        )
        monkeypatch.setattr(sidecar.GenericCollector, "collect_provider", lambda *a, **kw: ([], []))
        monkeypatch.setattr(sidecar, "_post_credential_manifest", lambda **kw: None)
        monkeypatch.setattr(sidecar, "http_post_signed_with_retry", self._post)
        real_open = builtins.open

        def _open(file: Any, *args: Any, **kwargs: Any) -> Any:
            if isinstance(file, (str, Path)) and Path(file) in self.locked:
                raise PermissionError(13, "locked")
            return real_open(file, *args, **kwargs)

        monkeypatch.setattr(builtins, "open", _open)
        self.daemon = sidecar.DaemonRunner({"api_url": "http://x", "api_key": "k"})

    def _post(self, url: str, payload: dict[str, Any], *args: Any, **kwargs: Any) -> tuple:
        self.sent.append(sorted(event["session_id"] for event in payload["events"]))
        self.accounts.extend(event["account_id"] for event in payload["events"])
        return True, {} if self.accept else {"events_error": "db"}, 200

    def write(self, name: str, age: timedelta) -> Path:
        path = self.logs / f"{name}.jsonl"
        path.write_text(self.turn(name, datetime.now(UTC) - age))
        return path

    def run(self) -> list[str]:
        self.sent.clear()
        self.daemon.run_once(providers=[self.provider])
        return [name for batch in self.sent for name in batch]

    def state(self) -> dict[str, Any]:
        path = sidecar.get_sidecar_dir() / "event-watermark.json"
        return json.loads(path.read_text())


@pytest.fixture(params=sorted(PROVIDERS))
def host(request, monkeypatch, tmp_path) -> Host:
    return Host(monkeypatch, tmp_path, request.param)


def _a_locked_b_read(host: Host) -> Path:
    a = host.write("a", timedelta(minutes=30))
    host.write("b", timedelta(minutes=5))
    host.locked.add(a)
    assert host.run() == ["b"]
    return a


def test_turns_of_a_locked_file_are_sent_once_it_is_readable(host: Host) -> None:
    _a_locked_b_read(host)
    host.locked.clear()
    # Older than b's watermark and new to it: it must not be read from a's position.
    with (host.logs / "b.jsonl").open("a") as handle:
        handle.write(host.turn("b-old", datetime.now(UTC) - timedelta(minutes=20)))

    assert host.run() == ["a"]
    assert "unread_files" not in host.state()
    assert host.run() == []


def test_a_failed_push_sends_the_turns_again(host: Host) -> None:
    _a_locked_b_read(host)
    host.locked.clear()
    host.accept = False
    assert host.run() == ["a"]
    assert host.state()["unread_files"]

    host.accept = True
    assert host.run() == ["a"]
    assert "unread_files" not in host.state()


def test_the_position_survives_a_restart(host: Host) -> None:
    _a_locked_b_read(host)
    host.locked.clear()
    host.daemon = sidecar.DaemonRunner({"api_url": "http://x", "api_key": "k"})

    assert host.run() == ["a"]


def test_a_file_that_stays_unreadable(host: Host, caplog) -> None:
    caplog.set_level(logging.WARNING)
    _a_locked_b_read(host)
    host.write("c", timedelta(minutes=2))
    before = host.state()["unread_files"]

    assert host.run() == ["c"]
    assert host.run() == []

    warnings = [r.getMessage() for r in caplog.records if "Could not read" in r.getMessage()]
    assert warnings == ["Could not read log file a.jsonl (PermissionError)"]
    assert host.state()["unread_files"] == before
    host.locked.clear()
    assert host.run() == ["a"]


def test_a_deleted_file_is_forgotten(host: Host) -> None:
    a = _a_locked_b_read(host)
    a.unlink()

    assert host.run() == []
    assert "unread_files" not in host.state()


def test_a_missing_directory_is_not_a_deletion(host: Host) -> None:
    _a_locked_b_read(host)
    away = host.logs.with_name("away")
    host.logs.rename(away)
    assert host.run() == []

    away.rename(host.logs)
    host.locked.clear()
    assert host.run() == ["a"]


def test_a_file_deleted_between_listing_and_opening(monkeypatch, host: Host, caplog) -> None:
    caplog.set_level(logging.WARNING)
    b = host.write("b", timedelta(minutes=5))
    finder = PROVIDERS[host.provider][0]
    monkeypatch.setattr(sidecar, finder, lambda: [host.logs / "gone.jsonl", b])

    assert host.run() == ["b"]
    assert "Could not read" not in caplog.text
    assert "unread_files" not in host.state()


def test_a_remembered_file_stays_with_its_account(host: Host) -> None:
    host.account = "a@example.com"
    host.write("seed", timedelta(minutes=60))
    assert host.run() == ["seed"]
    a = _a_locked_b_read(host)

    host.account = "other@example.com"
    host.locked.clear()
    assert host.run() == []
    with a.open("a") as handle:
        # Older than the scan margin, so the other login's watermark passes it.
        handle.write(host.turn("a-other", datetime.now(UTC) - timedelta(minutes=2)))
    assert host.run() == ["a"]
    assert host.accounts[-1] == "other@example.com"
    assert any(k.endswith("|a@example.com") for k in host.state()["unread_files"])

    # Back on the first login: its turn is delivered, the other login's is not.
    host.account = "a@example.com"
    assert host.run() == ["a"]
    assert host.accounts[-1] == "a@example.com"
    assert "unread_files" not in host.state()


@pytest.mark.parametrize("unlocked_after_switch", [False, True])
def test_a_switch_before_any_push_leaves_nothing_with_the_old_account(
    host: Host, unlocked_after_switch: bool
) -> None:
    host.account = "a@example.com"
    a = host.write("a", timedelta(minutes=30))
    host.locked.add(a)
    assert host.run() == []

    host.account = "b@example.com"
    if unlocked_after_switch:
        assert host.run() == []
    host.locked.clear()
    assert host.run() == ["a"]
    assert host.accounts[-1] == "b@example.com"
    assert "unread_files" not in host.state()

    host.account = "a@example.com"
    assert host.run() == []


def _codex_login(root: Path, email: str) -> None:
    claims = base64.urlsafe_b64encode(json.dumps({"email": email}).encode()).decode()
    (root / "auth.json").write_text(json.dumps({"tokens": {"id_token": f"x.{claims}.x"}}))


def test_codex_positions_expire_while_no_root_is_visible(monkeypatch, tmp_path) -> None:
    host = Host(monkeypatch, tmp_path, "chatgpt")
    monkeypatch.setattr(sidecar, "custom_login_dirs", lambda env: [tmp_path / "away"])
    old = (datetime.now(UTC) - timedelta(days=365)).isoformat()
    state = sidecar.get_sidecar_dir() / "event-watermark.json"
    state.parent.mkdir(parents=True, exist_ok=True)
    state.write_text(
        json.dumps({"unread_files": {"chatgpt|default": {str(tmp_path / "a"): [[old, None]]}}})
    )

    assert host.run() == []
    assert "unread_files" not in host.state()


def test_codex_directories_read_their_own_remembered_files(monkeypatch, tmp_path) -> None:
    host = Host(monkeypatch, tmp_path, "chatgpt")
    custom = tmp_path / "work"
    for root, name, age in ((custom, "a", 30), (tmp_path / ".codex", "b", 5)):
        sessions = root / "sessions"
        sessions.mkdir(parents=True)
        (sessions / f"{name}.jsonl").write_text(
            host.turn(name, datetime.now(UTC) - timedelta(minutes=age))
        )
        _codex_login(root, f"{name}@example.com")
    a = (custom / "sessions" / "a.jsonl").resolve()
    monkeypatch.setattr(sidecar, "custom_login_dirs", lambda env: [custom])
    host.locked.add(a)

    assert host.run() == ["b"]
    assert list(host.state()["unread_files"]) == ["chatgpt|a@example.com"]
    host.locked.clear()
    assert host.run() == ["a"]
    assert host.accounts[-1] == "a@example.com"
    assert "unread_files" not in host.state()


@pytest.mark.parametrize(("age_days", "kept"), [(31, True), (40, False)])
def test_an_old_position_is_dropped(tmp_path: Path, age_days: int, kept: bool) -> None:
    log = tmp_path / "a.jsonl"
    log.write_text("")
    position = (datetime.now(UTC) - timedelta(days=age_days)).isoformat()
    state = tmp_path / "wm.json"
    state.write_text(
        json.dumps({"unread_files": {"chatgpt|default": {str(log.resolve()): [[position, None]]}}})
    )
    watermark = EventWatermark(state)

    reads = watermark.begin_read("chatgpt", "other", [], datetime.now(UTC), 30)
    watermark.finish_read(reads)
    watermark.commit()

    assert ("unread_files" in json.loads(state.read_text())) is kept


def test_a_first_run_position_outlives_the_next_cycle(tmp_path: Path) -> None:
    log = tmp_path / "a.jsonl"
    log.write_text("")
    state = tmp_path / "wm.json"
    watermark = EventWatermark(state)
    long_ago = datetime.now(UTC) - timedelta(days=365)
    reads = watermark.begin_read("chatgpt", "default", [log], long_ago, 30)
    reads.failed(log, PermissionError(), logging.getLogger(__name__))
    watermark.finish_read(reads)

    second = EventWatermark(state)
    assert log in second.begin_read("chatgpt", "default", [log], datetime.now(UTC), 30).ranges


def test_parser_reports_unreadable_files(tmp_path: Path) -> None:
    from scripts.sidecar_pkg.unread_files import FileReads

    reads = FileReads()
    # A directory cannot be opened as a file.
    assert parse_chatgpt_events([tmp_path], "x", datetime.now(UTC), reads=reads) == []
    assert reads.unreadable == {tmp_path}
