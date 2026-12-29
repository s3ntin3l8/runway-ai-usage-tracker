"""The sidecar records why it stopped (#1768)."""

from __future__ import annotations

import faulthandler
import logging
import os
import signal
import subprocess
import sys
import threading
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from scripts import sidecar
from scripts.sidecar_pkg import exit_diagnostics

REPO_ROOT = Path(__file__).resolve().parents[2]
DEAD_PID = 999_999
SECRET = "sk-abcdefghijklmnopqrstuvwxyz012345"  # pragma: allowlist secret


@pytest.fixture
def sidecar_dir(tmp_path, monkeypatch):
    """An isolated sidecar directory; process-wide hooks and logging are restored."""
    monkeypatch.setattr(sidecar, "get_sidecar_dir", lambda: tmp_path)
    monkeypatch.setattr(sidecar, "_pid_is_alive", lambda pid: False)
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)
    monkeypatch.setattr(threading, "excepthook", threading.excepthook)
    monkeypatch.setattr(exit_diagnostics, "_state", exit_diagnostics._State())
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    faults_were_on = faulthandler.is_enabled()
    yield tmp_path
    sidecar.remove_pid_file()
    faulthandler.disable()
    if exit_diagnostics._state.fault_fd is not None:
        os.close(exit_diagnostics._state.fault_fd)
    if faults_were_on:
        faulthandler.enable()
    for handler in root.handlers:
        if handler not in handlers:
            handler.close()
    root.handlers[:], root.level = handlers, level


def _log(sidecar_dir: Path) -> str:
    return (sidecar_dir / "sidecar.log").read_text(encoding="utf-8")


def _raise_in_worker() -> None:
    def boom() -> None:
        raise RuntimeError(f"worker blew up with {SECRET}")

    worker = threading.Thread(target=boom, name="test-worker")
    worker.start()
    worker.join()


def _assert_hooks_reach_the_log(sidecar_dir: Path) -> None:
    assert faulthandler.is_enabled()
    assert (sidecar_dir / exit_diagnostics.FAULT_LOG_NAME).exists()
    assert sys.excepthook is exit_diagnostics._log_uncaught
    _raise_in_worker()
    log = _log(sidecar_dir)
    assert "Uncaught exception in thread test-worker" in log
    assert "RuntimeError: worker blew up" in log
    assert SECRET not in log


def _run_headless(monkeypatch, *, during_run=lambda: None) -> None:
    """One `--run-once` through the daemon's real startup entry point."""
    monkeypatch.setattr(sys, "argv", ["sidecar", "--run-once"])
    monkeypatch.setattr(sidecar, "load_config", lambda *a, **k: {"api_url": "x", "api_key": "y"})
    for name in ("configure_login_dirs", "_sync_claude_telemetry", "setup_signal_handlers"):
        monkeypatch.setattr(sidecar, name, MagicMock())
    monkeypatch.setattr("atexit.register", lambda fn: None)
    monkeypatch.setattr("scripts.sidecar_pkg.self_update.reclaim_stale_state", lambda: None)
    monkeypatch.setattr("scripts.sidecar_pkg.self_update._PRE_EXEC_HOOKS", [])
    runner = MagicMock()
    runner.return_value.run_once.side_effect = during_run
    monkeypatch.setattr(sidecar, "DaemonRunner", runner)
    sidecar.main()


def test_headless_startup_installs_the_hooks(sidecar_dir, monkeypatch):
    _run_headless(monkeypatch, during_run=lambda: _assert_hooks_reach_the_log(sidecar_dir))
    assert _log(sidecar_dir).count("Sidecar exiting: run-once complete") == 1


def test_headless_config_error_is_logged(sidecar_dir, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["sidecar"])
    monkeypatch.setattr(sidecar, "load_config", MagicMock(side_effect=SystemExit(1)))
    with pytest.raises(SystemExit):
        sidecar.main()
    assert "Sidecar exiting: fatal error, unusable config file" in _log(sidecar_dir)


@pytest.mark.parametrize("command", ["self-update", "rollback"])
@pytest.mark.parametrize("ok", [True, False])
def test_manual_update_commands_log_the_exit(sidecar_dir, monkeypatch, command, ok):
    monkeypatch.setattr(sys, "argv", ["sidecar", f"--{command}"])
    monkeypatch.setattr(sidecar, "load_config", lambda *a, **k: {})
    target = f"scripts.sidecar_pkg.self_update.{command.replace('-', '_')}"
    monkeypatch.setattr(target, lambda *a, **k: ok)
    with pytest.raises(SystemExit) as exited:
        sidecar.main()
    assert exited.value.code == (0 if ok else 1)
    assert _log(sidecar_dir).count(f"Sidecar exiting: {command} (manual CLI run)") == 1


def test_stale_pid_file_warns_with_pid_and_last_seen(sidecar_dir, monkeypatch):
    (sidecar_dir / "sidecar.log").write_text(
        "2026-01-02 03:04:05,678 - root - INFO - last words\n  a traceback line\n",
        encoding="utf-8",
    )
    (sidecar_dir / "sidecar.pid").write_text(str(DEAD_PID))
    _run_headless(monkeypatch)
    assert (
        f"previous sidecar run (PID {DEAD_PID}) did not exit cleanly; "
        "last seen in the log at 2026-01-02 03:04:05,678"
    ) in _log(sidecar_dir)


def test_clean_exit_then_start_does_not_warn(sidecar_dir, monkeypatch):
    _run_headless(monkeypatch)
    sidecar.remove_pid_file()  # what the atexit cleanup does
    _run_headless(monkeypatch)
    assert "did not exit cleanly" not in _log(sidecar_dir)


def test_last_seen_falls_back_to_the_rotated_log(tmp_path):
    log = tmp_path / "sidecar.log"
    log.write_text("", encoding="utf-8")
    assert exit_diagnostics._last_log_timestamp(log) is None
    (tmp_path / "sidecar.log.1").write_text("2026-05-06 07:08:09,000 - x\n", encoding="utf-8")
    assert exit_diagnostics._last_log_timestamp(log) == "2026-05-06 07:08:09,000"


def test_only_the_first_exit_reason_is_logged(monkeypatch, caplog):
    monkeypatch.setattr(exit_diagnostics, "_state", exit_diagnostics._State())
    caplog.set_level(logging.INFO)
    exit_diagnostics.log_exit("first")
    exit_diagnostics.log_exit("second")
    exit_diagnostics.exit_aborted()
    exit_diagnostics.log_exit("third")
    reasons = [r.getMessage() for r in caplog.records]
    assert reasons == ["Sidecar exiting: first", "Sidecar exiting: third"]


def test_uncaught_main_thread_exception_is_logged_with_a_reason(monkeypatch, caplog):
    monkeypatch.setattr(exit_diagnostics, "_state", exit_diagnostics._State())
    error = ValueError("broken")
    exit_diagnostics._log_uncaught(ValueError, error, None)
    assert "Uncaught exception" in caplog.text
    assert "Sidecar exiting: fatal error (ValueError)" in caplog.text


def _stub_tray_startup(sidecar_dir: Path, monkeypatch):
    """Everything around ``__main__.main()``'s logging and lock handling, faked."""
    pytest.importorskip("pystray")
    pytest.importorskip("PIL")
    from sidecar_app import __main__ as tray_main

    monkeypatch.setattr(sys, "argv", ["runway-sidecar"])
    monkeypatch.setattr("atexit.register", lambda fn: None)
    monkeypatch.setattr("app.core.console.force_utf8_console", lambda: None)
    monkeypatch.setattr("scripts.sidecar_pkg.self_update._PRE_EXEC_HOOKS", [])
    monkeypatch.setattr("scripts.sidecar_pkg.self_update.reclaim_stale_state", lambda: None)
    monkeypatch.setattr("scripts.sidecar_pkg.self_update.running_from_disk_image", lambda: False)
    monkeypatch.setattr(exit_diagnostics, "watch_termination_signals", MagicMock())
    for name in (
        "write_template_config",
        "watch_config",
        "TrayDaemon",
        "SidecarTray",
        "UpdateChecker",
        "SettingsServer",
        "install_macos_url_handler",
        "_apply_config_overrides",
    ):
        monkeypatch.setattr(tray_main, name, MagicMock())
    for name in ("clear_quit", "ensure_relaunch_task"):
        monkeypatch.setattr(tray_main, name, MagicMock())
    monkeypatch.setattr(tray_main, "get_config_path", lambda: sidecar_dir / "config.json")
    return tray_main


def test_tray_startup_installs_the_hooks_and_logs_the_exit(sidecar_dir, monkeypatch):
    tray_main = _stub_tray_startup(sidecar_dir, monkeypatch)
    tray_main.SidecarTray.return_value.run.side_effect = lambda **k: _assert_hooks_reach_the_log(
        sidecar_dir
    )

    tray_main.main()

    assert "Sidecar exiting: tray loop ended" in _log(sidecar_dir)
    exit_diagnostics.watch_termination_signals.assert_called_once()


def test_relaunch_over_a_dead_process_warns(sidecar_dir, monkeypatch):
    """The relaunch task takes over before logging is set up; the warning must survive."""
    tray_main = _stub_tray_startup(sidecar_dir, monkeypatch)
    monkeypatch.setattr(sys, "argv", ["runway-sidecar", tray_main.RELAUNCH_ARG])
    monkeypatch.setattr(tray_main, "relaunch_suppressed", lambda: False)
    logging.getLogger().handlers[:] = []  # a fresh process has none
    (sidecar_dir / "sidecar.log").write_text(
        "2026-01-02 03:04:05,678 - root - INFO - last words\n", encoding="utf-8"
    )
    (sidecar_dir / "sidecar.pid").write_text(str(DEAD_PID))

    tray_main.main()

    log = _log(sidecar_dir)
    assert f"previous sidecar run (PID {DEAD_PID}) did not exit cleanly" in log
    assert "last seen in the log at 2026-01-02 03:04:05,678" in log


@pytest.mark.skipif(os.name == "nt", reason="POSIX signals")
def test_sigterm_is_logged_while_the_main_thread_is_blocked(tmp_path):
    """The tray's main thread sits in native code, where a plain handler never runs."""
    script = """
import logging, sys, threading
from scripts.sidecar_pkg import exit_diagnostics
logging.basicConfig(filename=sys.argv[1], level=logging.INFO)
exit_diagnostics.watch_termination_signals(lambda: logging.info("released"))
print("ready", flush=True)
lock = threading.Lock(); lock.acquire(); lock.acquire()
"""
    log = tmp_path / "out.log"
    process = subprocess.Popen(
        [sys.executable, "-c", script, str(log)],
        cwd=REPO_ROOT,
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert process.stdout.readline().strip() == "ready"
        process.send_signal(signal.SIGTERM)
        assert process.wait(timeout=30) == 0
    finally:
        process.kill()
        process.stdout.close()
    content = log.read_text()
    assert "Sidecar exiting: received SIGTERM" in content
    assert "released" in content


@pytest.mark.skipif(sys.platform != "darwin", reason="AppKit notification")
def test_appkit_terminate_is_logged(monkeypatch, caplog):
    """pystray's Ctrl-C and a macOS logout end the process without running atexit."""
    foundation = pytest.importorskip("Foundation")
    monkeypatch.setattr(exit_diagnostics, "_state", exit_diagnostics._State())
    caplog.set_level(logging.INFO)
    center = MagicMock()
    monkeypatch.setattr(foundation, "NSNotificationCenter", center)
    released = MagicMock()

    exit_diagnostics._watch_app_termination(released)
    add = center.defaultCenter.return_value.addObserverForName_object_queue_usingBlock_
    name, _sender, _queue, block = add.call_args.args
    block(None)

    assert name == "NSApplicationWillTerminateNotification"
    assert "Sidecar exiting: macOS terminated the application" in caplog.text
    released.assert_called_once_with()
