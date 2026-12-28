"""Update-invalidated Keychain re-authorization detection, notice, and one-click recovery."""

import json
import os
from unittest.mock import Mock

import pytest

from app.models.source_controls import SourceSyncRequest
from scripts.sidecar_pkg import keychain_client, source_consent, source_settings, source_setup
from scripts.sidecar_pkg.source_consent import REAUTH_REQUIRED_STATE, SourcePolicy
from scripts.sidecar_pkg.source_protocol import SourceClient
from sidecar_app import tray


@pytest.fixture
def env(tmp_path, monkeypatch):
    config = SourcePolicy.change(
        {"api_url": "https://synthetic.example"}, "anthropic.claude-code", read=True
    )
    config = SourcePolicy.change(config, "anthropic.chrome", read=True)
    state_path = tmp_path / "source-reads.json"
    identity = ["cdhash-v1"]
    monkeypatch.setattr(source_consent, "current_helper_identity", lambda: identity[0])
    policy = SourcePolicy(config)
    policy.configure_state(state_path)
    monkeypatch.setattr(source_consent, "POLICY", policy)
    monkeypatch.setattr(keychain_client, "_CLIENT", None)
    monkeypatch.setattr(source_settings, "_safari_report", lambda _: {})
    return config, state_path, identity


def _authorize(source_ids: list[str], identity_fn=None) -> source_setup.SetupController:
    controller = source_setup.SetupController(
        launch=lambda _source_id: True,
        verify=lambda source_id, ticket: source_consent.POLICY.record_read(ticket) or True,
        code_identity=identity_fn,
    )
    controller.start_all(source_ids)
    controller.wait(2)
    return controller


def test_same_identity_gives_no_reauthorization_notice(env, tmp_path):
    config, state_path, _identity = env
    _authorize(["anthropic.claude-code"])

    restarted = SourcePolicy(config)
    restarted.configure_state(state_path)
    source_consent.POLICY = restarted

    report = source_settings.report(config)
    row = next(r for r in report["sources"] if r["id"] == "anthropic.claude-code")
    assert row["state"].startswith("Authorized (checked ")
    assert row["state_reason"] is None
    assert report["reauthorization_count"] == 0
    assert restarted.pending_reauthorization_notice() is None


def test_changed_identity_marks_sources_reports_count_and_notifies_once_per_change(
    env, tmp_path, monkeypatch
):
    config, state_path, identity = env
    _authorize(["anthropic.claude-code", "anthropic.chrome"])

    saved_text = state_path.read_text(encoding="utf-8")
    saved = json.loads(saved_text)
    assert saved["anthropic.claude-code"]["helper_identity"] == "cdhash-v1"
    assert not any(
        word in saved_text
        for word in ("secret", "token", "cookie", "account", "synthetic.example", "generation")
    )

    # Simulate app update: new cdhash, fresh process state, and even a blocked read/group.
    identity[0] = "cdhash-v2"
    restarted = SourcePolicy(config)
    restarted.configure_state(state_path)
    restarted.record_block(restarted.ticket("anthropic.chrome"), "denied")
    monkeypatch.setattr(source_consent, "POLICY", restarted)
    monkeypatch.setattr(
        keychain_client,
        "access_groups_blocked",
        lambda groups: "claude-code" in groups,
    )

    monkeypatch.setattr(source_settings.sys, "platform", "darwin")
    report = source_settings.report(config)
    by_id = {r["id"]: r for r in report["sources"]}
    assert by_id["anthropic.claude-code"]["state"] == REAUTH_REQUIRED_STATE
    assert by_id["anthropic.claude-code"]["state_reason"] == "app_updated"
    assert by_id["anthropic.chrome"]["state"] == REAUTH_REQUIRED_STATE
    assert by_id["anthropic.chrome"]["state_reason"] == "app_updated"
    assert report["reauthorization_count"] == 2

    # Source report sent to Fleet carries state and state_reason.
    payload = SourceClient(config, tmp_path / "control.json").payload(config, report)
    SourceSyncRequest.model_validate(payload)
    fleet_by_id = {r["source_id"]: r for r in payload["sources"]}
    assert fleet_by_id["anthropic.claude-code"]["state"] == REAUTH_REQUIRED_STATE
    assert fleet_by_id["anthropic.claude-code"]["state_reason"] == "app_updated"

    # Tray notification fires once for this identity change, not on repeat checks/restarts.
    monkeypatch.setattr(tray.sys, "platform", "darwin")
    instance = tray.SidecarTray.__new__(tray.SidecarTray)
    instance._icon = Mock()
    assert instance.notify_reauthorization() is True
    instance._icon.notify.assert_called_once()
    msg, title = instance._icon.notify.call_args.args
    assert "2 sources need re-authorization after the update" in msg
    assert "Re-authorization Needed" in title

    instance._icon.notify.reset_mock()
    assert instance.notify_reauthorization() is False
    instance._icon.notify.assert_not_called()

    # A second restart on the same cdhash-v2 also does not re-notify.
    restarted_again = SourcePolicy(config)
    restarted_again.configure_state(state_path)
    monkeypatch.setattr(source_consent, "POLICY", restarted_again)
    assert instance.notify_reauthorization() is False
    instance._icon.notify.assert_not_called()


def test_reauthorizing_records_new_identity_and_clears_notice(env, monkeypatch):
    config, state_path, identity = env
    _authorize(["anthropic.claude-code"])

    # Update changes cdhash and restarts the sidecar.
    identity[0] = "cdhash-v2"
    restarted = SourcePolicy(config)
    restarted.configure_state(state_path)
    monkeypatch.setattr(source_consent, "POLICY", restarted)
    assert restarted.needs_reauthorization("anthropic.claude-code") is True
    assert restarted.reauthorization_count() == 1

    # One-click Authorize N enabled re-authorizes and records the new identity.
    controller = _authorize(["anthropic.claude-code"])

    assert controller.state("anthropic.claude-code") == "Limited"
    assert restarted.needs_reauthorization("anthropic.claude-code") is False
    assert restarted.reauthorization_count() == 0
    assert restarted.pending_reauthorization_notice() is None

    saved = json.loads(state_path.read_text(encoding="utf-8"))
    assert saved["anthropic.claude-code"]["helper_identity"] == "cdhash-v2"
    assert "notified_helper_identity" not in saved["anthropic.claude-code"]

    # A subsequent update notifies once again.
    identity[0] = "cdhash-v3"
    restarted = SourcePolicy(config)
    restarted.configure_state(state_path)
    monkeypatch.setattr(source_consent, "POLICY", restarted)
    pending = restarted.pending_reauthorization_notice()
    assert pending is not None
    assert "1 source needs re-authorization after the update" in pending[0]


def test_successful_read_refreshes_helper_identity_across_restart(env):
    config, state_path, identity = env
    _authorize(["anthropic.claude-code"])

    identity[0] = "cdhash-v2"
    restarted = SourcePolicy(config)
    restarted.configure_state(state_path)
    restarted.record_read(restarted.ticket("anthropic.claude-code"))

    restarted_again = SourcePolicy(config)
    restarted_again.configure_state(state_path)
    assert restarted_again.needs_reauthorization("anthropic.claude-code") is False
    assert restarted_again.read_state("anthropic.claude-code").startswith("Authorized (checked ")
    assert restarted_again.pending_reauthorization_notice() is None


def test_failed_tray_notification_does_not_suppress_retry(env, monkeypatch):
    config, state_path, identity = env
    _authorize(["anthropic.claude-code"])

    identity[0] = "cdhash-v2"
    restarted = SourcePolicy(config)
    restarted.configure_state(state_path)
    monkeypatch.setattr(source_consent, "POLICY", restarted)
    monkeypatch.setattr(tray.sys, "platform", "darwin")

    instance = tray.SidecarTray.__new__(tray.SidecarTray)
    instance._icon = Mock()
    instance._icon.notify.side_effect = RuntimeError("notifications disabled")
    assert instance.notify_reauthorization() is False

    saved = json.loads(state_path.read_text(encoding="utf-8"))
    assert "notified_helper_identity" not in saved["anthropic.claude-code"]

    instance._icon.notify.side_effect = None
    assert instance.notify_reauthorization() is True
    instance._icon.notify.assert_called()
    assert instance.notify_reauthorization() is False


def test_current_helper_identity_returns_none_off_darwin(monkeypatch):
    monkeypatch.setattr(source_consent.sys, "platform", "linux")
    assert source_consent.current_helper_identity() is None


def test_current_helper_identity_returns_none_when_helper_missing(monkeypatch, tmp_path):
    monkeypatch.setattr(source_consent.sys, "platform", "darwin")
    monkeypatch.setattr(keychain_client, "native_helper_path", lambda: tmp_path / "absent")
    assert source_consent.current_helper_identity() is None


def test_identity_is_read_from_the_helper_file_never_the_running_binary(monkeypatch, tmp_path):
    """The pre-#1416 code used SecCodeCopySelf (the app binary, new every release)."""
    helper = tmp_path / "kc_helper"
    helper.write_bytes(b"")
    calls: list[tuple[str, tuple]] = []

    class Function:
        def __init__(self, name, result):
            self.name, self.result = name, result

        def __call__(self, *args):
            calls.append((self.name, args))
            return self.result

    class Library:
        def __init__(self, results):
            self.results = results

        def __getattr__(self, name):
            function = Function(name, self.results.get(name, 0))
            setattr(self, name, function)
            return function

    libraries = {
        "Security": Library({"SecStaticCodeCreateWithPath": -1}),  # stop after the lookup
        "CoreFoundation": Library({"CFURLCreateFromFileSystemRepresentation": 1}),
    }
    monkeypatch.setattr(source_consent.sys, "platform", "darwin")
    monkeypatch.setattr(keychain_client, "native_helper_path", lambda: helper)
    monkeypatch.setattr(
        source_consent.ctypes, "CDLL", lambda path: libraries[path.rsplit("/", 1)[-1]]
    )

    assert source_consent.current_helper_identity() is None
    names = [name for name, _ in calls]
    assert "SecCodeCopySelf" not in names
    assert "SecStaticCodeCreateWithPath" in names
    url = next(args for name, args in calls if name == "CFURLCreateFromFileSystemRepresentation")
    assert url[1] == os.fsencode(helper)
    assert ("CFRelease", (1,)) in [
        (n, tuple(getattr(a, "value", a) for a in args)) for n, args in calls
    ]


def test_state_written_by_a_newer_build_survives_a_rollback(env, monkeypatch):
    """Unknown keys are dropped, not a reason to discard the whole state file."""
    config, state_path, _identity = env
    _authorize(["anthropic.claude-code"])
    saved = json.loads(state_path.read_text(encoding="utf-8"))
    saved["anthropic.claude-code"]["field_from_a_newer_build"] = "x"
    state_path.write_text(json.dumps(saved), encoding="utf-8")

    restarted = SourcePolicy(config)
    restarted.configure_state(state_path)
    assert restarted.read_state("anthropic.claude-code").startswith("Authorized (checked ")
    restarted.record_read(restarted.ticket("anthropic.claude-code"))
    record = json.loads(state_path.read_text(encoding="utf-8"))["anthropic.claude-code"]
    assert "field_from_a_newer_build" not in record


def test_legacy_main_binary_identity_is_ignored_and_replaced_on_read(env, monkeypatch):
    config, state_path, _identity = env
    _authorize(["anthropic.claude-code"])

    # A state file written before this fix holds the main app's cdhash under the old keys.
    saved = json.loads(state_path.read_text(encoding="utf-8"))
    record = saved["anthropic.claude-code"]
    record.pop("helper_identity")
    record["code_identity"] = "old-app-cdhash"
    record["notified_code_identity"] = "old-app-cdhash"
    state_path.write_text(json.dumps(saved), encoding="utf-8")

    restarted = SourcePolicy(config)
    restarted.configure_state(state_path)
    monkeypatch.setattr(source_consent, "POLICY", restarted)
    assert restarted.needs_reauthorization("anthropic.claude-code") is False
    assert restarted.pending_reauthorization_notice() is None

    restarted.record_read(restarted.ticket("anthropic.claude-code"))
    saved = json.loads(state_path.read_text(encoding="utf-8"))["anthropic.claude-code"]
    assert saved["helper_identity"] == "cdhash-v1"
    assert "code_identity" not in saved
    assert "notified_code_identity" not in saved


def test_unavailable_helper_identity_gives_no_notice(env, monkeypatch):
    config, state_path, identity = env
    _authorize(["anthropic.claude-code"])

    identity[0] = None
    restarted = SourcePolicy(config)
    restarted.configure_state(state_path)
    assert restarted.needs_reauthorization("anthropic.claude-code") is False
    assert restarted.pending_reauthorization_notice() is None
