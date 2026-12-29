"""Tray Quit keeps the relaunch task away until a logon or manual start."""

import importlib
import json
import runpy
import sys
from unittest.mock import MagicMock

import pytest

# pystray/Pillow live in the optional `desktop` extra, which CI may not install.
pytest.importorskip("pystray")
pytest.importorskip("PIL")

from scripts.sidecar_pkg import runtime_cleanup, self_update  # noqa: E402
from sidecar_app import __main__ as tray_main  # noqa: E402
from sidecar_app import relaunch, tray  # noqa: E402
from tests.unit.test_sidecar_relaunch import EXE, windows  # noqa: E402, F401

# Kept from before the autouse fixture stubs it.
_REAL_SWAP_CHECK = self_update.update_swap_in_progress


class _StartedError(Exception):
    """main() got past the relaunch gate."""


@pytest.fixture(autouse=True)
def _gate(monkeypatch, tmp_path):
    monkeypatch.setenv("RUNWAY_CONFIG_DIR", str(tmp_path))
    # test_sidecar_autostart re-imports the module: patch the live one.
    autostart = importlib.import_module("sidecar_app.autostart")
    monkeypatch.setattr(autostart, "relaunch_allowed", lambda: True)
    monkeypatch.setattr(self_update, "update_swap_in_progress", lambda: False)
    monkeypatch.setattr(
        runtime_cleanup, "release_retired_runtime", MagicMock(side_effect=_StartedError)
    )


def _quit_from_menu() -> None:
    instance = tray.SidecarTray(MagicMock(), {}, MagicMock())
    items = {item.text: item for item in instance._build_menu().items}
    items["Quit"](MagicMock())


def _launch(monkeypatch, *args: str) -> None:
    monkeypatch.setattr(sys, "argv", ["RunwaySidecar.exe", *args])
    tray_main.main()


def test_relaunch_after_a_crash_starts(monkeypatch):
    with pytest.raises(_StartedError):
        _launch(monkeypatch, "--relaunch")


def test_quit_suppresses_relaunch_until_a_logon_or_manual_start(monkeypatch):
    _quit_from_menu()
    _launch(monkeypatch, "--relaunch")  # returns without starting
    with pytest.raises(_StartedError):
        _launch(monkeypatch)  # the Run value and a double click pass no flag
    assert not relaunch.relaunch_suppressed()
    with pytest.raises(_StartedError):
        _launch(monkeypatch, "--relaunch")


def _past_the_lock(monkeypatch, tmp_path, *, lock: bool) -> None:
    """Let main() run up to the single-instance lock, without touching the host."""
    from sidecar_app.daemon import _sidecar

    monkeypatch.setattr(runtime_cleanup, "release_retired_runtime", MagicMock())
    monkeypatch.setattr(tray_main, "setup_logging", MagicMock())
    monkeypatch.setattr(_sidecar, "ensure_dirs", MagicMock())
    monkeypatch.setattr(_sidecar, "get_sidecar_dir", lambda: tmp_path)
    monkeypatch.setattr(_sidecar, "write_pid_file", lambda: lock)
    monkeypatch.setattr(tray_main.atexit, "register", MagicMock())
    monkeypatch.setattr(self_update, "register_pre_exec_hook", MagicMock())
    monkeypatch.setattr(self_update, "reclaim_stale_state", MagicMock())
    monkeypatch.setattr(tray_main, "get_config_path", MagicMock(side_effect=_StartedError))


def test_startup_upgrades_a_run_value_only_install(monkeypatch, tmp_path, windows):  # noqa: F811
    registry, scheduler = windows
    autostart = importlib.import_module("sidecar_app.autostart")
    registry.values[autostart._WIN_REG_PATH] = f'"{EXE}"'
    _past_the_lock(monkeypatch, tmp_path, lock=True)
    monkeypatch.setattr(tray_main, "ensure_relaunch_task", autostart.ensure_relaunch_task)
    with pytest.raises(_StartedError):
        _launch(monkeypatch)
    assert list(scheduler.tasks) == ["Runway Sidecar (alex)"]


def test_relaunch_of_a_running_sidecar_is_a_no_op(monkeypatch, tmp_path):
    _past_the_lock(monkeypatch, tmp_path, lock=False)
    _launch(monkeypatch, "--relaunch")  # returns instead of reaching the config
    tray_main.setup_logging.assert_not_called()
    tray_main.atexit.register.assert_not_called()


def test_relaunch_during_an_update_swap_does_not_start(monkeypatch, tmp_path):
    install = tmp_path / "RunwaySidecar.exe"
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(self_update, "_install_path", lambda: install)
    monkeypatch.setattr(self_update, "update_swap_in_progress", _REAL_SWAP_CHECK)
    entry = {"sha256": None, "version": ""}
    self_update._windows_transaction_path(install).write_text(
        json.dumps({"original": entry, "incoming": entry, "previous": entry, "helper_pid": None})
    )
    assert relaunch.relaunch_suppressed()
    _launch(monkeypatch, "--relaunch")  # returns before release_retired_runtime


def test_register_login_item_flag_registers_and_exits(monkeypatch):
    autostart = importlib.import_module("sidecar_app.autostart")
    install = MagicMock()
    monkeypatch.setattr(autostart, "install_login_item", install)
    monkeypatch.setattr(sys, "argv", ["RunwaySidecar.exe", "--register-login-item"])
    with pytest.raises(SystemExit) as exit_info:
        runpy.run_path(tray_main.__file__)
    assert exit_info.value.code == 0
    install.assert_called_once_with()


@pytest.mark.parametrize("ok", [True, False])
def test_rollback_drops_the_task_and_restores_it_on_failure(monkeypatch, ok):
    calls = []
    monkeypatch.setattr(tray, "remove_relaunch_task", lambda: calls.append("remove"))
    monkeypatch.setattr(tray, "ensure_relaunch_task", lambda: calls.append("ensure"))
    monkeypatch.setattr(self_update, "rollback", lambda _version: calls.append("rollback") or ok)
    assert tray._roll_back("v1.0.0") is ok
    assert calls == ["remove", "rollback"] + ([] if ok else ["ensure"])
