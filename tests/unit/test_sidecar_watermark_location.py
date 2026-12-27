"""The event watermark lives in the config dir and belongs to one server."""

import json
import os
import subprocess
import sys
import threading
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from scripts.sidecar_pkg.event_watermark import open_event_watermark

ROOT = Path(__file__).resolve().parents[2]
URL_A = "http://127.0.0.1:1111"
URL_B = "http://127.0.0.1:2222"


class _Stub:
    """A server that accepts every push and remembers the event ids."""

    def __init__(self) -> None:
        received: list[str] = []
        self.received = received

        class Handler(BaseHTTPRequestHandler):
            def _reply(self) -> None:
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"{}")

            def do_GET(self) -> None:
                self._reply()

            def do_POST(self) -> None:
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                received.extend(e["event_id"] for e in body.get("events") or [])
                self._reply()

            def log_message(self, *args: object) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def stubs():
    servers = [_Stub(), _Stub()]
    yield servers
    for server in servers:
        server.close()


@pytest.fixture
def home(tmp_path):
    """A HOME with one Claude transcript holding one recent message."""
    home = tmp_path / "home"
    project = home / ".claude" / "projects" / "demo"
    project.mkdir(parents=True)
    record = {
        "type": "assistant",
        "timestamp": (datetime.now(UTC) - timedelta(hours=1)).isoformat(),
        "sessionId": "session-1",
        "requestId": "req_1",
        "cwd": str(home),
        "message": {
            "id": "msg_1",
            "role": "assistant",
            "model": "claude-sonnet-5",
            "usage": {"input_tokens": 10, "output_tokens": 5},
        },
    }
    (project / "session-1.jsonl").write_text(json.dumps(record) + "\n")
    return home


def _run_once(home: Path, config_dir: Path, server_url: str) -> None:
    sidecar_dir = config_dir / "sidecar"
    sidecar_dir.mkdir(parents=True, exist_ok=True)
    (sidecar_dir / "config.json").write_text(
        json.dumps(
            {
                "api_url": server_url,
                "api_key": "test-key",  # pragma: allowlist secret
                "providers": ["anthropic"],
            }
        )
    )
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("RUNWAY_", "INGEST_", "CLAUDE_", "ANTHROPIC_"))
    }
    env.update(
        HOME=str(home),
        USERPROFILE=str(home),
        APPDATA=str(home / "AppData"),
        XDG_CONFIG_HOME=str(home / ".config"),
        XDG_DATA_HOME=str(home / ".local" / "share"),
        RUNWAY_CONFIG_DIR=str(config_dir),
    )
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "sidecar.py"), "--run-once"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr


def test_two_config_dirs_each_send_the_event(tmp_path, home, stubs):
    prod, dev = stubs
    _run_once(home, tmp_path / "prod", prod.url)
    _run_once(home, tmp_path / "dev", dev.url)

    assert len(prod.received) == 1
    assert dev.received == prod.received


def test_a_new_server_url_receives_the_bootstrap_history(tmp_path, home, stubs):
    old, new = stubs
    _run_once(home, tmp_path / "cfg", old.url)
    _run_once(home, tmp_path / "cfg", new.url)

    assert len(old.received) == 1
    assert new.received == old.received


@pytest.fixture
def default_dirs(tmp_path, monkeypatch):
    """Point HOME at tmp_path, with no config dir override."""
    monkeypatch.delenv("RUNWAY_CONFIG_DIR", raising=False)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setenv("APPDATA", str(tmp_path / "AppData"))
    monkeypatch.setattr("platform.system", lambda: "Linux")
    legacy = tmp_path / ".config" / "runway-sidecar" / "event-watermark.json"
    legacy.parent.mkdir(parents=True)
    legacy.write_text(
        json.dumps(
            {
                "last_pushed_ts": {"anthropic|a": "2026-01-02T00:00:00+00:00"},
                # The key is str(path), which has a backslash on Windows.
                "anthropic_transcripts": {str(Path("/t.jsonl")): {"account": "a", "offset": 42}},
            }
        )
    )
    return legacy, tmp_path / ".config" / "runway" / "sidecar" / "event-watermark.json"


def test_migration_keeps_positions_and_adopts_the_url(default_dirs):
    legacy, current = default_dirs

    watermark = open_event_watermark(URL_A + "/")

    assert not legacy.exists()
    assert json.loads(current.read_text())["server_url"] == URL_A
    assert watermark.last_pushed("anthropic", "a") == datetime(2026, 1, 2, tzinfo=UTC)
    assert watermark.anthropic_transcript(Path("/t.jsonl"), "a")["offset"] == 42
    # The adopted URL counts: another server starts over.
    assert open_event_watermark(URL_B).last_pushed("anthropic", "a") is None


def test_the_old_file_is_migrated_only_once(default_dirs):
    legacy, current = default_dirs
    current.parent.mkdir(parents=True)
    current.write_text(json.dumps({"last_pushed_ts": {}}))

    assert open_event_watermark(URL_A).last_pushed("anthropic", "a") is None
    assert legacy.exists()


def test_a_custom_config_dir_leaves_the_old_file_alone(default_dirs, tmp_path, monkeypatch):
    legacy, current = default_dirs
    monkeypatch.setenv("RUNWAY_CONFIG_DIR", str(tmp_path / "dev"))

    assert open_event_watermark(URL_A).last_pushed("anthropic", "a") is None
    assert legacy.exists()
    assert not current.exists()


def test_a_changed_url_is_saved_only_after_a_push(default_dirs):
    open_event_watermark(URL_A)
    changed = open_event_watermark(URL_B)

    # Nothing accepted yet, so going back keeps the old server's positions.
    assert open_event_watermark(URL_A).last_pushed("anthropic", "a") is not None

    changed.commit()
    assert open_event_watermark(URL_B).anthropic_transcript(Path("/t.jsonl"), "a") == {}
    assert open_event_watermark(URL_A).last_pushed("anthropic", "a") is None


def test_a_login_switch_does_not_save_a_changed_url_early(default_dirs):
    first = open_event_watermark(URL_A)
    first.note_login("anthropic", "anthropic", "a")
    changed = open_event_watermark(URL_B)

    changed.note_login("anthropic", "anthropic", "b")

    assert open_event_watermark(URL_A).last_pushed("anthropic", "a") is not None
