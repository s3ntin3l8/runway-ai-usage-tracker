"""Characterization tests for ``GenericCollector.collect_provider`` orchestration.

Pin the consent gating and ``blocked_origins`` behavior that the rule-handler /
provider-hook split must preserve.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import scripts.sidecar as sidecar
from scripts.sidecar_pkg import source_consent as consent
from scripts.sidecar_pkg.source_catalog_data import KEYCHAIN_RULES
from tests.unit._sidecar_helpers import isolate_host_credentials  # noqa: F401


def _set_platform(monkeypatch, system: str) -> None:
    monkeypatch.setattr(sidecar, "platform", SimpleNamespace(system=lambda: system))


def test_darwin_consent_gate_skips_then_stamps_cookie_candidates(monkeypatch):
    _set_platform(monkeypatch, "Darwin")
    rule = next(r for r in KEYCHAIN_RULES["ollama"]["rules"] if r["type"] == "cookie")
    origin = "cookie:ollama/Chrome/Profile 1/Network/Cookies"
    monkeypatch.setattr(
        sidecar.BrowserCookieExtractor,
        "get_macos_candidates",
        staticmethod(lambda *_args: [("browser-cookie", origin)]),
    )
    config = {"name": "Ollama", "rules": [rule]}
    hints = {"ollama": {origin: "a@example.com"}}

    monkeypatch.setattr(consent, "POLICY", consent.SourcePolicy({}))
    cards, blocked = sidecar.GenericCollector.collect_provider(
        "ollama", config, account_label_hints=hints
    )
    assert cards == []
    assert blocked == []

    monkeypatch.setattr(
        consent, "POLICY", consent.SourcePolicy(consent.SourcePolicy.enable_all({}))
    )
    cards, blocked = sidecar.GenericCollector.collect_provider(
        "ollama", config, account_label_hints=hints
    )
    assert blocked == []
    assert len(cards) == 1
    card = cards[0]
    assert card["unit"] == "cookie"
    assert card["account_id"] == "a@example.com"
    stamp = card["metadata"]["keychain_consent"]
    assert stamp["source_id"] == "ollama.chrome"


def test_darwin_untrusted_rule_never_reaches_its_handler(monkeypatch):
    _set_platform(monkeypatch, "Darwin")
    rule = {
        **next(r for r in KEYCHAIN_RULES["ollama"]["rules"] if r["type"] == "cookie"),
        "domains": ["evil.example"],
    }

    def fail_if_read(*_args, **_kwargs):
        raise AssertionError("untrusted rule reached the cookie handler")

    monkeypatch.setattr(
        sidecar.BrowserCookieExtractor,
        "get_macos_candidates",
        staticmethod(fail_if_read),
    )
    cards, blocked = sidecar.GenericCollector.collect_provider("ollama", {"rules": [rule]})
    assert cards == []
    assert blocked == []


def test_unresolved_unverifiable_provider_withholds_token_and_reports_reason(monkeypatch):
    monkeypatch.setenv("RUNWAY_TEST_KEY", "sk-test")
    config = {
        "rules": [{"type": "env", "variable": "RUNWAY_TEST_KEY", "mapping": {"value": "api_key"}}]
    }
    cards, blocked = sidecar.GenericCollector.collect_provider("acme", config)
    assert cards == []
    assert len(blocked) == 1
    entry = blocked[0]
    assert entry["provider_id"] == "acme"
    assert entry["reason"] == "token_withheld"
    assert entry["credential_origin"].startswith("env:RUNWAY_TEST_KEY")


def test_exact_origin_hint_resolves_and_stamps_identity(monkeypatch):
    monkeypatch.setenv("RUNWAY_TEST_KEY", "sk-test")
    config = {
        "rules": [{"type": "env", "variable": "RUNWAY_TEST_KEY", "mapping": {"value": "api_key"}}]
    }
    _, first_blocked = sidecar.GenericCollector.collect_provider("acme", config)
    origin = first_blocked[0]["credential_origin"]

    cards, blocked = sidecar.GenericCollector.collect_provider(
        "acme",
        config,
        account_label_hints={"acme": {origin: "a@example.com"}},
    )
    assert blocked == []
    assert len(cards) == 1
    assert cards[0]["account_id"] == "a@example.com"
    assert cards[0]["metadata"]["identity_pending"] is False


def test_provider_wide_hint_does_not_make_identity_strong(monkeypatch):
    monkeypatch.setenv("RUNWAY_TEST_KEY", "sk-test")
    config = {
        "rules": [{"type": "env", "variable": "RUNWAY_TEST_KEY", "mapping": {"value": "api_key"}}]
    }
    cards, blocked = sidecar.GenericCollector.collect_provider(
        "acme",
        config,
        account_label_hints={"acme": {"provider:acme": "legacy@example.com"}},
    )
    assert cards == []
    assert len(blocked) == 1
    assert blocked[0]["reason"] == "token_withheld"
    assert "account_id" not in blocked[0]


def test_unresolved_server_verifiable_provider_ships_pending_token(monkeypatch):
    monkeypatch.delenv("OPENCODE_ACCOUNT_LABEL", raising=False)
    monkeypatch.setenv("RUNWAY_TEST_KEY", "sk-test")
    config = {
        "rules": [{"type": "env", "variable": "RUNWAY_TEST_KEY", "mapping": {"value": "api_key"}}]
    }
    cards, blocked = sidecar.GenericCollector.collect_provider("opencode", config)
    assert len(cards) == 1
    card = cards[0]
    assert card["account_id"] is None
    assert card["metadata"]["api_key"] == "sk-test"  # pragma: allowlist secret
    assert card["metadata"]["identity_pending"] is True
    assert len(blocked) == 1
    assert blocked[0]["provider_id"] == "opencode"
    assert "reason" not in blocked[0]


def test_anthropic_file_identity_reports_claimed_account(monkeypatch, tmp_path):
    _set_platform(monkeypatch, "Linux")
    credentials = tmp_path / "creds.json"
    credentials.write_text(
        json.dumps(
            {
                "claudeAiOauth": {"accessToken": "oauth-token"},
                "oauthAccount": {"emailAddress": "Alice@Example.com"},
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(sidecar, "expand_file_rule_paths", lambda _paths: [credentials])
    config = {
        "name": "Claude",
        "icon": "C",
        "rules": [
            {
                "type": "file",
                "paths": [str(credentials)],
                "format": "json",
                "mapping": {"claudeAiOauth.accessToken": "oauth_token"},
            }
        ],
    }
    cards, blocked = sidecar.GenericCollector.collect_provider("anthropic", config)
    assert len(cards) == 1
    assert cards[0]["account_id"] == "alice@example.com"
    assert cards[0]["metadata"]["oauth_token"] == "oauth-token"
    assert blocked == [
        {
            "provider_id": "anthropic",
            "credential_origin": f"path:{credentials.resolve()}",
            "account_id": "alice@example.com",
        }
    ]
