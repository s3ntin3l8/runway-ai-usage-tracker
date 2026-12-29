"""The Windows relaunch task: registration, quit marker and relaunch guards."""

import importlib
import json
import logging
import os
import pathlib
import sys
from types import ModuleType
from unittest.mock import MagicMock

import pytest

from scripts.sidecar_pkg import self_update
from sidecar_app import relaunch, win_task

autostart: ModuleType
EXE = r"C:\Users\a & b\Runway Sidecar\RunwaySidecar.exe"


class FakeRegistry:
    """Just enough ``winreg`` for one value name under several keys."""

    HKEY_CURRENT_USER = "HKCU"
    KEY_READ = 1
    KEY_SET_VALUE = 2
    REG_SZ = 1

    def __init__(self) -> None:
        self.values: dict[str, object] = {}

    def OpenKey(self, _root, path, *_args):
        key = MagicMock()
        key.__enter__.return_value = path
        return key

    def QueryValueEx(self, path, _name):
        if path not in self.values:
            raise FileNotFoundError
        return self.values[path], 1

    def SetValueEx(self, path, _name, _reserved, _kind, value):
        self.values[path] = value

    def DeleteValue(self, path, _name):
        if self.values.pop(path, None) is None:
            raise FileNotFoundError


class FakeScheduler:
    """Stands in for ``schtasks.exe``."""

    def __init__(self) -> None:
        self.tasks: dict[str, str] = {}

    def __call__(self, argv, **_kwargs):
        verb, name = argv[1], argv[3]
        if verb == "/Create":
            self.tasks[name] = pathlib.Path(argv[5]).read_text(encoding="utf-16")
        elif name not in self.tasks:
            return MagicMock(returncode=1, stderr=b"not found")
        elif verb == "/Delete":
            del self.tasks[name]
        return MagicMock(returncode=0)


@pytest.fixture
def windows(monkeypatch, tmp_path):
    # test_sidecar_autostart re-imports the module: patch the live one.
    global autostart
    autostart = importlib.import_module("sidecar_app.autostart")
    registry, scheduler = FakeRegistry(), FakeScheduler()
    monkeypatch.setattr(autostart, "_SYSTEM", "Windows")
    monkeypatch.setattr(autostart, "winreg", registry, raising=False)
    monkeypatch.setattr(win_task.subprocess, "run", scheduler)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", EXE)
    monkeypatch.setenv("USERNAME", "alex")
    monkeypatch.setenv("USERDOMAIN", "BOX")
    monkeypatch.setenv("RUNWAY_CONFIG_DIR", str(tmp_path))
    return registry, scheduler


def test_toggle_registers_and_removes_the_task(windows):
    _, scheduler = windows
    autostart.install_login_item()
    assert autostart.is_login_item_installed()
    xml = scheduler.tasks["Runway Sidecar (alex)"]
    assert "a &amp; b" in xml
    assert "<Arguments>--relaunch</Arguments>" in xml
    assert "<Interval>PT9M</Interval>" in xml
    assert r"<UserId>BOX\alex</UserId>" in xml
    assert "<RunLevel>LeastPrivilege</RunLevel>" in xml
    assert "<ExecutionTimeLimit>PT0S</ExecutionTimeLimit>" in xml

    autostart.remove_login_item()
    assert not autostart.is_login_item_installed()
    assert scheduler.tasks == {}
    autostart.remove_login_item()  # idempotent


def test_from_source_registers_no_task(windows, monkeypatch):
    _, scheduler = windows
    monkeypatch.setattr(sys, "frozen", False)
    autostart.install_login_item()
    autostart.ensure_relaunch_task()
    assert scheduler.tasks == {}


def test_run_value_only_install_gets_the_task_on_startup(windows):
    registry, scheduler = windows
    registry.values[autostart._WIN_REG_PATH] = r'"D:\apps\RunwaySidecar.exe"'
    autostart.ensure_relaunch_task()
    assert r"<Command>D:\apps\RunwaySidecar.exe</Command>" in next(iter(scheduler.tasks.values()))


def test_startup_adds_nothing_without_launch_at_login(windows):
    _, scheduler = windows
    autostart.ensure_relaunch_task()
    assert scheduler.tasks == {}


def test_quit_suppresses_relaunch_until_a_normal_start(windows):
    autostart.install_login_item()
    assert not relaunch.relaunch_suppressed()
    relaunch.mark_quit()
    assert relaunch.relaunch_suppressed()
    relaunch.clear_quit()  # what a logon or manual start does
    assert not relaunch.relaunch_suppressed()


@pytest.mark.parametrize(
    ("approved", "suppressed"),
    [(b"\x02" + bytes(11), False), (b"\x03" + bytes(11), True)],
)
def test_task_manager_disable_suppresses_relaunch(windows, approved, suppressed):
    registry, _ = windows
    autostart.install_login_item()
    registry.values[autostart._WIN_APPROVED_PATH] = approved
    assert relaunch.relaunch_suppressed() is suppressed


def test_no_login_item_suppresses_relaunch(windows):
    assert relaunch.relaunch_suppressed()


@pytest.mark.parametrize(
    ("helper_pid", "age", "busy"),
    [(None, 0, True), (os.getpid(), 0, True), (2**22 + 1, 0, False), (None, 3600, False)],
    ids=["pid-not-recorded", "helper-alive", "helper-dead", "stale-record"],
)
def test_update_swap_in_progress(monkeypatch, tmp_path, helper_pid, age, busy):
    install = tmp_path / "RunwaySidecar.exe"
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(self_update, "_install_path", lambda: install)
    assert not self_update.update_swap_in_progress()
    entry = {"sha256": None, "version": ""}
    path = self_update._windows_transaction_path(install)
    path.write_text(
        json.dumps(
            {"original": entry, "incoming": entry, "previous": entry, "helper_pid": helper_pid}
        )
    )
    stamp = path.stat().st_mtime
    assert self_update.update_swap_in_progress(now=stamp + age) is busy


def test_lock_refusal_is_silent_and_leaves_logging_unconfigured(monkeypatch):
    root = logging.getLogger()
    monkeypatch.setattr(root, "handlers", [])

    def refuse() -> bool:
        logging.error("Sidecar already running")
        return False

    assert relaunch.acquire_lock_quietly(refuse, pytest.fail) is False
    assert root.handlers == []
