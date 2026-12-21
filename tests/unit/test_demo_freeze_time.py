"""The demo's fixed clock (DEMO_NOW): scripts/demo/freeze_time.py and its use in scripts/demo/instance.py."""

import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from scripts import dev_checks
from scripts.demo import instance
from scripts.demo.freeze_time import parse_demo_now

REPO = Path(__file__).resolve().parents[2]
NOW = "2026-10-15T10:00:00Z"


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (NOW, datetime(2026, 10, 15, 10, 0, tzinfo=UTC)),
        ("2026-10-15T10:00:00", datetime(2026, 10, 15, 10, 0, tzinfo=UTC)),
        ("2026-10-15 10:00:00+00:00", datetime(2026, 10, 15, 10, 0, tzinfo=UTC)),
        ("2026-10-15T12:00:00+02:00", datetime(2026, 10, 15, 10, 0, tzinfo=UTC)),
        ("20261015T100000", datetime(2026, 10, 15, 10, 0, tzinfo=UTC)),
    ],
)
def test_parse_demo_now_reads_an_iso_instant(value: str, expected: datetime) -> None:
    assert parse_demo_now(value) == expected


@pytest.mark.parametrize("value", ["2026-10-15", "20261015", "yesterday", "", "10:00"])
def test_parse_demo_now_refuses_what_is_not_an_instant(value: str) -> None:
    # A bare date would read as 00:00 UTC, a day off whatever browser clock the scenes pair it with.
    with pytest.raises(SystemExit):
        parse_demo_now(value)


def _run_frozen(tmp_path: Path, demo_now: str | None, *flags: str, body: str | None = None) -> str:
    script = tmp_path / "now.py"
    script.write_text(
        body or "from datetime import UTC, datetime\nprint(datetime.now(UTC).isoformat())\n"
    )
    env = {"PATH": "/usr/bin:/bin", "PYTHONPATH": str(REPO)}
    if demo_now is not None:
        env["DEMO_NOW"] = demo_now
    done = subprocess.run(
        [sys.executable, "-m", "scripts.demo.freeze_time", *flags, str(script)],
        cwd=REPO,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout.strip()


def test_the_target_runs_with_the_clock_at_demo_now(tmp_path: Path) -> None:
    ran = datetime.fromisoformat(_run_frozen(tmp_path, NOW))
    # The clock keeps ticking from DEMO_NOW, so timeouts behave; it does not jump to today.
    assert 0 <= (ran - datetime(2026, 10, 15, 10, 0, tzinfo=UTC)).total_seconds() < 30


def test_still_stops_the_clock_at_demo_now_but_not_the_monotonic_clock(tmp_path: Path) -> None:
    # The server runs still: a quota forecast projects from "now", so a ticking clock would make it
    # depend on when a page is rendered. asyncio's timers run on the monotonic clock, which keeps going.
    body = (
        "import time\n"
        "from datetime import UTC, datetime\n"
        "first, mono = datetime.now(UTC), time.monotonic()\n"
        "time.sleep(0.2)\n"
        "print(first.isoformat(), datetime.now(UTC).isoformat(), time.monotonic() - mono > 0.1)\n"
    )
    first, second, ticked = _run_frozen(tmp_path, NOW, "--still", body=body).split()
    assert datetime.fromisoformat(first) == datetime(2026, 10, 15, 10, 0, tzinfo=UTC)
    assert second == first
    assert ticked == "True"


def test_still_without_demo_now_runs_on_the_real_clock(tmp_path: Path) -> None:
    ran = datetime.fromisoformat(_run_frozen(tmp_path, None, "--still"))
    assert abs((datetime.now(UTC) - ran).total_seconds()) < 30


def test_without_demo_now_the_target_runs_on_the_real_clock(tmp_path: Path) -> None:
    ran = datetime.fromisoformat(_run_frozen(tmp_path, None))
    assert abs((datetime.now(UTC) - ran).total_seconds()) < 30


def test_python_runs_through_freeze_time_only_when_the_clock_is_fixed() -> None:
    plain = instance._python(["-m", "uvicorn", "app.main:app"], frozen=False)
    assert plain[1:] == ["-m", "uvicorn", "app.main:app"]
    frozen = instance._python(["-m", "uvicorn", "app.main:app"], frozen=True)
    assert frozen[1:] == ["-m", "scripts.demo.freeze_time", "uvicorn", "app.main:app"]
    script = instance._python(["scripts/x.py"], frozen=True)
    assert script[1:] == ["-m", "scripts.demo.freeze_time", "scripts/x.py"]
    still = instance._python(["-m", "uvicorn", "app.main:app"], frozen=True, still=True)
    assert still[1:] == ["-m", "scripts.demo.freeze_time", "--still", "uvicorn", "app.main:app"]
    # `still` only matters once the clock is fixed.
    assert instance._python(["-m", "uvicorn"], frozen=False, still=True)[1:] == ["-m", "uvicorn"]


def test_the_still_server_runs_without_the_rate_limiter(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DEMO_NO_RATELIMIT", raising=False)
    # Its windows expire on the wall clock, which stands still in the server: they would never reset.
    env = {"PATH": "/usr/bin"}
    assert instance._server_env(env, frozen=True) == {
        "PATH": "/usr/bin",
        "SIDECAR_VERSION_CHECK_ENABLED": "false",
        "RATELIMIT_ENABLED": "false",
    }
    assert instance._server_env(env, frozen=False) == {
        "PATH": "/usr/bin",
        "SIDECAR_VERSION_CHECK_ENABLED": "false",
    }


def test_a_ticking_demo_drops_the_rate_limiter_only_on_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    env = {"PATH": "/usr/bin"}
    monkeypatch.setenv("DEMO_NO_RATELIMIT", "1")
    assert instance._server_env(env, frozen=False) == {
        **env,
        "SIDECAR_VERSION_CHECK_ENABLED": "false",
        "RATELIMIT_ENABLED": "false",
    }
    for off in ("0", "false", "off", "no", ""):
        monkeypatch.setenv("DEMO_NO_RATELIMIT", off)
        assert instance._server_env(env, frozen=False) == {
            **env,
            "SIDECAR_VERSION_CHECK_ENABLED": "false",
        }


def test_an_invalid_demo_now_stops_the_demo_before_anything_starts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEMO_NOW", "2026-10-15")

    def boom(*args, **kwargs):
        raise AssertionError("the demo started with an invalid DEMO_NOW")

    monkeypatch.setattr(instance, "assert_ports_free", boom)
    monkeypatch.setattr(instance, "ensure_spa_built", boom)
    with pytest.raises(SystemExit):
        instance.start_demo()


class _StartedServer:
    """Stands in for the server `start_demo` spawns; it has already stopped."""

    def poll(self) -> int:
        return 0


def test_start_demo_runs_the_server_on_a_still_clock_without_the_rate_limiter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # `_python` and `_server_env` are tested alone; this pins that `start_demo` uses them for the
    # server (and not for the seed): dropping `still=True` or the server env would leave those green.
    monkeypatch.setenv("DEMO_NOW", "2026-10-15T10:00:00Z")
    monkeypatch.setattr(instance.tempfile, "gettempdir", lambda: str(tmp_path))
    monkeypatch.setattr(instance, "assert_ports_free", lambda ports: None)
    monkeypatch.setattr(instance, "ensure_spa_built", lambda: None)
    monkeypatch.setattr(dev_checks, "venv_python", lambda: Path("/venv/bin/python"))
    seed: dict[str, Any] = {}
    server: dict[str, Any] = {}

    def fake_run(argv, **kwargs):
        seed.update(argv=argv, env=kwargs["env"])

    def fake_popen(argv, **kwargs):
        server.update(argv=argv, env=kwargs["env"])
        return _StartedServer()

    monkeypatch.setattr(instance.subprocess, "run", fake_run)
    monkeypatch.setattr(instance.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(instance, "_wait_for_http", lambda url: None)
    monkeypatch.setattr(instance, "_wait_for_data_health", lambda url: None)

    demo = instance.start_demo()
    try:
        assert "--still" in server["argv"]
        assert server["env"]["RATELIMIT_ENABLED"] == "false"
        assert server["env"]["SIDECAR_VERSION_CHECK_ENABLED"] == "false"
        # The seed keeps a ticking clock (its rows need an order) and the default limiter.
        assert "--still" not in seed["argv"]
        assert "RATELIMIT_ENABLED" not in seed["env"]
        assert "SIDECAR_VERSION_CHECK_ENABLED" not in seed["env"]
    finally:
        demo.stop()
