"""Readers and the post-authorize clear agree on KeychainClient access groups."""

import platform

import pytest

from scripts import sidecar
from scripts.sidecar_pkg import (
    agy_keychain,
    keychain_client,
    macos_cookies,
    source_consent,
    source_settings,
    source_setup,
)
from scripts.sidecar_pkg import macos_keychain_store as keychain
from scripts.sidecar_pkg.source_catalog import KEYCHAIN_RULES, catalog
from scripts.sidecar_pkg.source_consent import SourcePolicy

# The suite stubs the worker API; keep the real one to reach the client.
_WORKER_CALL = keychain._WorkerAPI.call

# The registry rule types that lead each kind of source to the Keychain.
_RULE_TYPES = {
    "gh-cli": {"exec"},
    "claude-code": {"claude_code_keychain"},
    "desktop-oauth": {"claude_desktop_oauth"},
    "agy-cli": {"keychain"},
    "chrome": {"cookie"},
    "chromium": {"cookie"},
    "edge": {"cookie"},
    "desktop-session": {"cookie"},
}


@pytest.fixture
def client(monkeypatch, tmp_path):
    config: dict = {"api_url": "https://runway.example"}
    for source_id in catalog():
        config = SourcePolicy.change(config, source_id, read=True)
    policy = SourcePolicy(config)
    policy.configure_state(tmp_path / "reads.json")
    monkeypatch.setattr(source_consent, "POLICY", policy)
    monkeypatch.setattr(macos_cookies, "_KEY_CACHE", {})
    monkeypatch.setattr(macos_cookies, "_KEY_STATUS", {})
    fake = keychain_client.KeychainClient(command=["never-run"])
    monkeypatch.setattr(keychain_client, "_CLIENT", fake)
    return fake


def _drive_readers(source_id: str) -> None:
    """Run every production reader of one catalog source."""
    source = catalog()[source_id]
    suffix = source_id.partition(".")[2]
    rules = [
        r for r in KEYCHAIN_RULES[source.provider]["rules"] if r["type"] in _RULE_TYPES[suffix]
    ]
    assert rules, source_id
    if suffix in {"gh-cli", "claude-code", "agy-cli"}:
        sidecar.GenericCollector.collect_provider(source.provider, {"rules": rules})
    else:
        # Cookie and Desktop OAuth readers all take their key from storage_key.
        for service in source.services:
            with source_consent.rule_scope(source.provider, rules[0]):
                macos_cookies.storage_key(service)
    if source_id == agy_keychain.SOURCE_ID:
        sidecar._agy_keychain_value()


@pytest.mark.parametrize("source_id", sorted(catalog()))
def test_every_reader_group_is_one_the_authorize_clears(client, monkeypatch, source_id):
    groups: list[str] = []

    def read(service, account=None, *, group) -> bytes | None:
        groups.append(group)
        return None

    monkeypatch.setattr(platform, "system", lambda: "Darwin")
    monkeypatch.setattr(keychain, "read_secret", read)

    _drive_readers(source_id)

    assert groups, "no reader reached the Keychain"
    source = catalog()[source_id]
    assert set(groups) <= set(source_settings._source_groups(source_id, source.services))


def test_authorize_unblocks_the_antigravity_collector(client, monkeypatch):
    starts: list[None] = []

    def start():
        starts.append(None)
        # A reason that does not itself block, so only the dispatch is observed.
        raise keychain.KeychainError("failed")

    monkeypatch.setattr(keychain.sys, "platform", "darwin")
    monkeypatch.setattr(keychain._WorkerAPI, "call", _WORKER_CALL)
    monkeypatch.setattr(client, "_start", start)
    client.block_access("registry:gemini", "denied")
    assert sidecar._agy_keychain_value() is None
    assert starts == []

    controller = source_setup.SetupController(
        launch=lambda _source_id: True,
        verify=lambda _source_id, ticket: source_consent.POLICY.record_read(ticket) or True,
        code_identity=lambda: "synthetic",
    )
    controller.start(agy_keychain.SOURCE_ID)
    controller.wait(2)

    assert not client.access_blocked("registry:gemini")
    assert sidecar._agy_keychain_value() is None
    assert len(starts) == 1


def test_claude_code_and_github_cli_keep_their_group_names():
    claude = source_settings.access_group("anthropic.claude-code", "Claude Code-credentials")
    assert claude == "claude-code"
    assert source_settings.access_group("github.gh-cli", "gh:github.com") == "github-cli"
