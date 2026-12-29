"""Tray Quit keeps the relaunch task away until a logon or manual start."""

import importlib
import sys
from unittest.mock import MagicMock

import pytest

# pystray/Pillow live in the optional `desktop` extra, which CI may not install.
pytest.importorskip("pystray")
pytest.importorskip("PIL")

from scripts.sidecar_pkg import runtime_cleanup, self_update  # noqa: E402
from sidecar_app import __main__ as tray_main  # noqa: E402
from sidecar_app import relaunch, tray  # noqa: E402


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


@pytest.mark.parametrize("ok", [True, False])
def test_rollback_drops_the_task_and_restores_it_on_failure(monkeypatch, ok):
    calls = []
    monkeypatch.setattr(tray, "remove_relaunch_task", lambda: calls.append("remove"))
    monkeypatch.setattr(tray, "ensure_relaunch_task", lambda: calls.append("ensure"))
    monkeypatch.setattr(self_update, "rollback", lambda _version: calls.append("rollback") or ok)
    assert tray._roll_back("v1.0.0") is ok
    assert calls == ["remove", "rollback"] + ([] if ok else ["ensure"])
