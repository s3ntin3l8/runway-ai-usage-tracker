"""An exception in one cycle does not end the daemon's collection loop (#1693)."""

from __future__ import annotations

import threading
from types import SimpleNamespace
from typing import Any

import pytest

import scripts.sidecar as sidecar
from scripts.sidecar_pkg import source_protocol, source_settings, transport
from tests.unit._sidecar_helpers import isolate_host_credentials  # noqa: F401 — fixture

_CONFIG = {
    "api_url": "https://runway.example",
    "api_key": "synthetic",  # pragma: allowlist secret
    "device_api_url": "https://runway.example",
    "device_id": "a" * 32,
    "device_key": "synthetic-device-key",  # pragma: allowlist secret
}


def _offline(*args: Any, **kwargs: Any) -> Any:
    raise OSError("offline")


@pytest.fixture(autouse=True)
def _no_side_effects(monkeypatch, tmp_path) -> None:
    empty = SimpleNamespace(
        metrics=[],
        events=[],
        session_names=[],
        remote_sessions=None,
        error_count=0,
        completed_providers=[],
        cowork_batch=None,
        watermark=None,
    )
    monkeypatch.setattr(sidecar, "get_sidecar_dir", lambda: tmp_path)
    monkeypatch.setattr(sidecar, "scope_login_dirs", lambda _cfg: None)
    monkeypatch.setattr(sidecar, "run_collection", lambda _cfg, providers=None: empty)
    monkeypatch.setattr(sidecar, "queue_flush", lambda *a, **kw: None)
    monkeypatch.setattr(sidecar, "http_post_signed_with_retry", lambda *a, **kw: (True, {}, 200))
    monkeypatch.setattr(source_protocol, "CLIENT", None)
    monkeypatch.setattr(transport, "urlopen", _offline)


def _run_two_cycles() -> list[tuple[str, str | None]]:
    """Start a runner, wait for an "ok" status, stop it."""
    seen: list[tuple[str, str | None]] = []
    recovered = threading.Event()

    def _on_status(status: str) -> None:
        seen.append((status, runner.last_error))
        if status == "ok":
            recovered.set()

    runner = sidecar.DaemonRunner(dict(_CONFIG), on_status_change=_on_status)
    runner._heartbeat = 0.01
    runner.start()
    try:
        assert recovered.wait(timeout=10), f"no cycle ran after the failure: {seen}"
    finally:
        thread = runner._thread
        runner.stop()
    assert thread is not None and not thread.is_alive()
    return seen


def test_source_report_raising_once_does_not_stop_collection(monkeypatch) -> None:
    real_report = source_settings.report
    calls: list[int] = []

    def _report(config: dict[str, Any]) -> dict[str, Any]:
        calls.append(1)
        if len(calls) == 1:
            raise OSError("report failed")
        return real_report(config)

    monkeypatch.setattr(source_settings, "report", _report)

    seen = _run_two_cycles()

    assert seen[0] == ("err", "report failed")
    assert ("ok", None) in seen


def test_exception_escaping_a_cycle_does_not_stop_the_loop(monkeypatch) -> None:
    real_impl = sidecar.DaemonRunner._run_once_impl
    calls: list[int] = []

    def _impl(self: Any, providers: list[str] | None = None) -> bool:
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError
        return real_impl(self, providers=providers)

    monkeypatch.setattr(sidecar.DaemonRunner, "_run_once_impl", _impl)

    seen = _run_two_cycles()

    assert seen[0] == ("err", "RuntimeError")
    assert ("ok", None) in seen


def test_stop_ends_the_loop_during_the_sleep_after_a_failure(monkeypatch) -> None:
    failed = threading.Event()

    def _impl(self: Any, providers: list[str] | None = None) -> bool:
        raise RuntimeError("always")

    def _on_status(status: str) -> None:
        failed.set()
        raise ValueError("callback failed")

    monkeypatch.setattr(sidecar.DaemonRunner, "_run_once_impl", _impl)
    runner = sidecar.DaemonRunner(dict(_CONFIG), on_status_change=_on_status)
    runner._heartbeat = 600
    runner.start()
    try:
        assert failed.wait(timeout=10)
        thread = runner._thread
        assert thread is not None
        thread.join(timeout=0.2)
        assert thread.is_alive()
    finally:
        runner.stop()
    assert not thread.is_alive()


@pytest.mark.parametrize("value", [None, 3, {"anthropic.claude-code": None}])
def test_sync_accepts_a_malformed_withdrawals_value(value, tmp_path) -> None:
    config = {**_CONFIG, "keychain_withdrawals": value}

    assert source_protocol.sync(config, tmp_path / "state.json", source_settings.report) is False
    assert source_protocol.CLIENT is not None
    assert source_protocol.CLIENT.sync_reason == "network"


def test_raising_status_callback_keeps_the_cycle_error(monkeypatch) -> None:
    def _collect(_cfg: dict[str, Any], providers: list[str] | None = None) -> Any:
        raise OSError("collection failed")

    def _on_status(status: str) -> None:
        raise ValueError("callback failed")

    monkeypatch.setattr(sidecar, "run_collection", _collect)
    runner = sidecar.DaemonRunner(dict(_CONFIG), on_status_change=_on_status)

    assert runner.run_once() is False
    assert runner.last_error == "collection failed"


def test_unconfirmed_withdrawal_generation_is_reported_pending() -> None:
    config = {**_CONFIG, "keychain_withdrawals": {"anthropic.claude-code": 2}}

    rows = {row["id"]: row for row in source_settings.report(config)["sources"]}

    assert rows["anthropic.claude-code"]["state"] == "Withdrawal pending"
