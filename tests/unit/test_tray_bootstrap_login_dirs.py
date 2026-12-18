"""The tray bootstrap must honour claude_config_dirs / codex_home / auto_update like the CLI daemon."""

from unittest.mock import MagicMock

import pytest

# pystray/Pillow live in the optional `desktop` extra, which CI may not install.
pytest.importorskip("pystray")
pytest.importorskip("PIL")

from sidecar_app import __main__ as tray_main  # noqa: E402
from sidecar_app.daemon import _sidecar  # noqa: E402


def test_apply_login_dirs_calls_configure_login_dirs(monkeypatch):
    spy = MagicMock()
    monkeypatch.setattr(_sidecar, "configure_login_dirs", spy)
    cfg = {"claude_config_dirs": ["/x"], "codex_home": "/y"}
    tray_main._apply_login_dirs(cfg)
    spy.assert_called_once_with(cfg)


def test_apply_login_dirs_failure_only_logs(monkeypatch):
    monkeypatch.setattr(
        _sidecar, "configure_login_dirs", MagicMock(side_effect=RuntimeError("boom"))
    )
    tray_main._apply_login_dirs({})  # must not raise


def test_apply_login_dirs_populates_extras(monkeypatch):
    monkeypatch.setattr(_sidecar.local_paths, "LOGIN_DIR_EXTRAS", {})
    tray_main._apply_login_dirs({"claude_config_dirs": ["/a/b"]})
    assert any("/a/b" in str(v) for v in _sidecar.local_paths.LOGIN_DIR_EXTRAS.values())


def test_tray_auto_update_config_beats_server_flag_across_reload(monkeypatch):
    """Tray config `auto_update: false` is reported even when the fleet flag is true."""
    monkeypatch.setattr(_sidecar, "_AUTO_UPDATE_LOCAL", None)
    monkeypatch.setattr(_sidecar, "_AUTO_UPDATE_SERVER", True)
    monkeypatch.setattr(_sidecar, "_UPDATE_CHANNEL", "stable")

    tray_main._apply_config_overrides({"auto_update": False})
    assert _sidecar._reported_update_settings()[1] is False

    # Hot reload with the same value keeps it; removing the key defers to the server.
    tray_main._apply_config_overrides({"auto_update": False})
    assert _sidecar._reported_update_settings()[1] is False
    tray_main._apply_config_overrides({})
    assert _sidecar._reported_update_settings()[1] is True
    tray_main._apply_config_overrides({"auto_update": False})
    assert _sidecar._reported_update_settings()[1] is False
