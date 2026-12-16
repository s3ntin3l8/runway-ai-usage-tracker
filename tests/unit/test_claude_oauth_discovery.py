"""Native credential discovery stays read-only, isolated and account scoped."""

import base64
import hashlib
import json
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from scripts.sidecar_pkg import macos_keychain_store as keychain
from scripts.sidecar_pkg.macos_keychain_store import KeychainError
from scripts.sidecar_pkg.source_catalog_data import KEYCHAIN_RULES
from tests.macos_cookie_fixtures import approved_keychain_readers  # noqa: F401

ACCOUNT = "11111111-1111-4111-8111-111111111111"
SLOT = f"acct:{ACCOUNT}|client:org:api.anthropic.com:user:profile user:inference"


def encrypted(value):
    key = hashlib.pbkdf2_hmac("sha1", b"synthetic-key", b"saltysalt", 1003, 16)
    pad = padding.PKCS7(128).padder()
    raw = json.dumps(value).encode()
    padded = pad.update(raw) + pad.finalize()
    enc = Cipher(algorithms.AES(key), modes.CBC(b" " * 16)).encryptor()
    return base64.b64encode(b"v10" + enc.update(padded) + enc.finalize()).decode()


@pytest.fixture
def desktop(tmp_path, monkeypatch):
    from scripts.sidecar_pkg import source_consent as consent
    from scripts.sidecar_pkg.source_catalog_data import KEYCHAIN_RULES

    rule = next(
        r for r in KEYCHAIN_RULES["anthropic"]["rules"] if r["type"] == "claude_desktop_oauth"
    )
    token = consent._RULE.set(("anthropic", rule))
    from scripts.sidecar_pkg import macos_cookies

    monkeypatch.setattr(macos_cookies, "_KEY_CACHE", {})
    calls = []

    def lookup(service, account=None, **kwargs):
        calls.append((service, account))
        return b"synthetic-key\n"

    monkeypatch.setattr(keychain, "read_secret", lookup)
    path = tmp_path / "config.json"
    yield path, calls
    consent._RULE.reset(token)


def test_desktop_deduplicates_v2_and_never_forwards_refresh(desktop):
    from scripts.sidecar_pkg.claude_desktop import read_oauth_candidates

    path, calls = desktop
    entry = {"token": "test-access", "refreshToken": "never-forward", "expiresAt": 4102444800000}
    path.write_text(
        json.dumps(
            {k: encrypted({SLOT: entry}) for k in ("oauth:tokenCache", "oauth:tokenCacheV2")}
        )
    )
    result = read_oauth_candidates(path)
    assert len(result) == 1
    tokens, origin = result[0]
    assert tokens == {
        "oauth_token": "test-access",
        "expiry_date": "4102444800000",
        "oauth_account_uuid": ACCOUNT,
        "oauth_read_only": "1",
    }
    assert origin.startswith("keychain:Claude Desktop/oauth/")
    assert "never-forward" not in repr(result)
    assert len(calls) == 1
    assert calls[0] == ("Claude Safe Storage", None)


def test_desktop_rereads_rotation_without_repeating_keychain(desktop):
    from scripts.sidecar_pkg.claude_desktop import read_oauth_candidates

    path, calls = desktop
    results = []
    for token in ("first", "second"):
        path.write_text(
            json.dumps(
                {
                    "oauth:tokenCacheV2": encrypted(
                        {SLOT: {"token": token, "expiresAt": 4102444800000}}
                    )
                }
            )
        )
        results.append(read_oauth_candidates(path)[0])
    assert [r[0]["oauth_token"] for r in results] == ["first", "second"]
    assert results[0][1] == results[1][1]
    assert len(calls) == 1


@pytest.mark.parametrize(
    "entry",
    [
        None,
        [],
        {"refreshToken": "secret"},
        {"token": 42},
        {"token": "access", "expiresAt": "invalid"},
    ],
)
def test_desktop_unsupported_entries_are_not_credentials(desktop, entry):
    from scripts.sidecar_pkg.claude_desktop import read_oauth_candidates

    path, _ = desktop
    path.write_text(json.dumps({"oauth:tokenCacheV2": encrypted({SLOT: entry})}))
    assert read_oauth_candidates(path) == []


def test_desktop_opt_out_never_accesses_store(desktop, monkeypatch):
    from scripts.sidecar_pkg.claude_desktop import read_oauth_candidates

    path, calls = desktop
    monkeypatch.setenv("RUNWAY_CLAUDE_DESKTOP_CREDENTIALS", "0")
    path.write_text("not-json")
    assert read_oauth_candidates(path) == []
    assert calls == []


def test_v2_removed_slot_cannot_fall_back_to_legacy_token(desktop):
    from scripts.sidecar_pkg.claude_desktop import read_oauth_candidates

    path, _ = desktop
    path.write_text(
        json.dumps(
            {
                "oauth:tokenCacheV2": encrypted({SLOT: None}),
                "oauth:tokenCache": encrypted(
                    {SLOT: {"token": "stale-legacy", "expiresAt": 4102444800000}}
                ),
            }
        )
    )
    assert read_oauth_candidates(path) == []


def test_distinct_desktop_account_slots_remain_independent(desktop):
    from scripts.sidecar_pkg.claude_desktop import read_oauth_candidates

    path, _ = desktop
    other = SLOT.replace(ACCOUNT, "22222222-2222-4222-8222-222222222222")
    path.write_text(
        json.dumps(
            {
                "oauth:tokenCacheV2": encrypted(
                    {
                        SLOT: {"token": "first", "expiresAt": 1},
                        other: {"token": "second", "expiresAt": 4102444800000},
                    }
                )
            }
        )
    )
    result = read_oauth_candidates(path)
    assert len(result) == 2
    assert result[0][1] != result[1][1]
    assert {r[0]["oauth_account_uuid"] for r in result} == {
        ACCOUNT,
        "22222222-2222-4222-8222-222222222222",
    }


@pytest.mark.parametrize(
    "blob", ["invalid-base64!", base64.b64encode(b"v20unsupported").decode(), encrypted([])]
)
def test_desktop_bad_encryption_does_not_leak_data(desktop, blob, caplog):
    from scripts.sidecar_pkg.claude_desktop import read_oauth_candidates

    path, _ = desktop
    path.write_text(json.dumps({"oauth:tokenCacheV2": blob}))
    assert read_oauth_candidates(path) == []
    assert blob not in caplog.text


def test_production_rule_emits_pending_oauth_without_inheriting_other_account(desktop, monkeypatch):
    from scripts import sidecar

    path, _ = desktop
    monkeypatch.setattr(sidecar.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(sidecar.Path, "home", lambda: path.parent)
    actual = path.parent / "Library/Application Support/Claude/config.json"
    actual.parent.mkdir(parents=True)
    actual.write_text(
        json.dumps(
            {
                "oauth:tokenCacheV2": encrypted(
                    {SLOT: {"token": "access", "expiresAt": 4102444800000}}
                )
            }
        )
    )
    cards, blocked = sidecar.GenericCollector.collect_provider(
        "anthropic",
        {
            "rules": [
                next(
                    rule
                    for rule in KEYCHAIN_RULES["anthropic"]["rules"]
                    if rule["type"] == "claude_desktop_oauth"
                )
            ]
        },
        account_label_hints={"anthropic": {"provider:anthropic": "wrong@example.com"}},
    )
    assert len(cards) == len(blocked) == 1
    assert cards[0]["metadata"]["identity_pending"] is True
    assert cards[0]["account_id"] is None
    assert cards[0]["metadata"]["oauth_account_uuid"] == ACCOUNT


def test_code_services_separate_explicit_default_and_override(tmp_path, monkeypatch):
    from scripts.sidecar_pkg.claude_code_keychain import service_candidates

    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    monkeypatch.delenv("CLAUDE_SECURESTORAGE_CONFIG_DIR", raising=False)
    assert service_candidates([]) == ["Claude Code-credentials"]
    root = tmp_path / "work"
    expected = "Claude Code-credentials-" + hashlib.sha256(str(root).encode()).hexdigest()[:8]
    assert service_candidates([root]) == ["Claude Code-credentials", expected]
    monkeypatch.setenv("CLAUDE_SECURESTORAGE_CONFIG_DIR", "")
    assert service_candidates([root]) == ["Claude Code-credentials"]


def test_code_denial_is_not_retried_and_errors_are_sanitized(monkeypatch, caplog):
    from scripts import sidecar  # noqa: F401 - initialize before subprocess isolation
    from scripts.sidecar_pkg import claude_code_keychain as helper

    calls = []

    def deny(service, account=None, **kwargs):
        calls.append((service, account))
        raise KeychainError("timed_out")

    monkeypatch.setattr(keychain, "read_secret", deny)
    for _ in range(2):
        assert helper.read_candidates([], {"claudeAiOauth.accessToken": "oauth_token"}) == []
    assert len(calls) == 1
    assert calls[0][1] == helper.account_name()
    assert "secret-output" not in caplog.text


def test_code_reads_rotated_values_and_expiry_without_exporting_refresh(monkeypatch):
    from scripts.sidecar_pkg import claude_code_keychain as helper

    monkeypatch.delenv("CLAUDE_SECURESTORAGE_CONFIG_DIR", raising=False)
    values = iter(["first", "second"])

    def lookup(service, account=None, **kwargs):
        return (
            json.dumps(
                {
                    "claudeAiOauth": {
                        "accessToken": next(values),
                        "refreshToken": "private",
                        "expiresAt": 4102444800000,
                    }
                }
            )
        ).encode()

    monkeypatch.setattr(keychain, "read_secret", lookup)
    mapping = {
        "claudeAiOauth.accessToken": "oauth_token",
        "claudeAiOauth.refreshToken": "refresh_token",
        "claudeAiOauth.expiresAt": "expiry_date",
    }
    results = [helper.read_candidates([], mapping)[0] for _ in range(2)]
    assert [r[0]["oauth_token"] for r in results] == ["first", "second"]
    assert all(
        r[0]["expiry_date"] == "4102444800000" and "refresh_token" not in r[0] for r in results
    )


def test_code_denial_suppresses_all_service_prompts_until_restart(monkeypatch, tmp_path):
    from scripts import sidecar  # noqa: F401
    from scripts.sidecar_pkg import claude_code_keychain as helper

    monkeypatch.delenv("CLAUDE_SECURESTORAGE_CONFIG_DIR", raising=False)
    calls = []

    def denied(service, account=None, **kwargs):
        calls.append((service, account))
        raise KeychainError("unavailable")

    monkeypatch.setattr(keychain, "read_secret", denied)
    for _ in range(2):
        assert helper.read_candidates([tmp_path / "a", tmp_path / "b"], {}) == []
    assert len(calls) == 1


def test_code_multiple_directories_keep_account_tokens_separate(monkeypatch, tmp_path):
    from scripts import sidecar  # noqa: F401
    from scripts.sidecar_pkg import claude_code_keychain as helper

    monkeypatch.delenv("CLAUDE_SECURESTORAGE_CONFIG_DIR", raising=False)
    roots = [tmp_path / "personal", tmp_path / "work"]
    services = helper.service_candidates(roots)

    def lookup(service, account=None, **kwargs):
        if service == services[0]:
            return None
        account = "personal@example.com" if service == services[1] else "work@example.com"
        return (
            json.dumps(
                {"claudeAiOauth": {"accessToken": account}, "oauthAccount": {"email": account}}
            )
        ).encode()

    monkeypatch.setattr(keychain, "read_secret", lookup)
    result = helper.read_candidates(
        roots, {"claudeAiOauth.accessToken": "oauth_token", "oauthAccount.email": "account_id"}
    )
    assert len(result) == 2 and result[0][1] != result[1][1]
    assert [(tokens["oauth_token"], tokens["account_id"]) for tokens, _ in result] == [
        ("personal@example.com", "personal@example.com"),
        ("work@example.com", "work@example.com"),
    ]


def test_code_secure_storage_override_uses_only_its_unicode_normalized_service(
    monkeypatch, tmp_path
):
    import unicodedata

    from scripts.sidecar_pkg.claude_code_keychain import service_candidates

    override = str(tmp_path / "cafe\u0301")
    monkeypatch.setenv("CLAUDE_SECURESTORAGE_CONFIG_DIR", override)
    expected = (
        "Claude Code-credentials-"
        + hashlib.sha256(unicodedata.normalize("NFC", override).encode()).hexdigest()[:8]
    )
    assert service_candidates([tmp_path / "unrelated"]) == [expected]


def test_code_decoder_is_standalone_and_handles_declared_identity_alternatives(monkeypatch):
    import sys

    from scripts.sidecar_pkg import claude_code_keychain as helper

    monkeypatch.delenv("CLAUDE_SECURESTORAGE_CONFIG_DIR", raising=False)
    monkeypatch.setitem(sys.modules, "scripts.sidecar", None)
    monkeypatch.setattr(
        keychain,
        "read_secret",
        lambda service, account=None, **kwargs: (
            json.dumps(
                {
                    "claudeAiOauth": {"accessToken": "access"},
                    "oauthAccount": {"email": "person@example.com"},
                }
            )
        ).encode(),
    )
    result = helper.read_candidates(
        [],
        {
            "claudeAiOauth.accessToken": "oauth_token",
            "oauthAccount.emailAddress|oauthAccount.email": "account_id",
        },
    )
    assert result[0][0]["account_id"] == "person@example.com"


@pytest.mark.parametrize("provider_hint", [None, "ops@example.com"])
def test_native_credential_origin_is_not_written_to_diagnostic_logs(
    monkeypatch, caplog, provider_hint
):
    from scripts import sidecar
    from scripts.sidecar_pkg import claude_desktop

    monkeypatch.setattr(sidecar.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(
        claude_desktop,
        "read_oauth_candidates",
        lambda path: [
            (
                {"oauth_token": "private-access", "oauth_read_only": "1"},
                "keychain:Claude Desktop/oauth/private-origin",
            )
        ],
    )
    cards, _ = sidecar.GenericCollector.collect_provider(
        "anthropic",
        {
            "rules": [
                next(
                    rule
                    for rule in KEYCHAIN_RULES["anthropic"]["rules"]
                    if rule["type"] == "claude_desktop_oauth"
                )
            ]
        },
        account_label_hints={"anthropic": {"provider:anthropic": provider_hint}}
        if provider_hint
        else None,
    )
    assert cards
    assert "private-access" not in caplog.text
    assert "private-origin" not in caplog.text


def test_withheld_provider_hint_does_not_log_credential_origin(monkeypatch, caplog):
    from scripts import sidecar

    monkeypatch.setenv("RUNWAY_TEST_PRIVATE_KEY", "private-access")
    monkeypatch.setattr(
        sidecar, "fingerprinted_credential_origin", lambda *args: "env:private-origin"
    )
    monkeypatch.setattr(sidecar, "_opencode_local_key_binding", lambda *args, **kwargs: "ambiguous")
    cards, blocked = sidecar.GenericCollector.collect_provider(
        "opencode",
        {
            "rules": [
                {
                    "type": "env",
                    "variable": "RUNWAY_TEST_PRIVATE_KEY",
                    "mapping": {"value": "api_key"},
                }
            ]
        },
        account_label_hints={"opencode": {"provider:opencode": "ops@example.com"}},
    )
    assert cards  # Forwarded for exact-source server verification despite the withheld hint.
    assert blocked == [{"provider_id": "opencode", "credential_origin": "env:private-origin"}]
    assert "provider-wide account hint withheld" in caplog.text
    assert "private-origin" not in caplog.text
    assert "private-access" not in caplog.text
    assert "ops@example.com" not in caplog.text


@pytest.mark.parametrize("cache_name", ["oauth:tokenCacheV2", "oauth:tokenCache"])
def test_desktop_emits_exactly_the_keys_the_registry_rule_declares(desktop, cache_name):
    from scripts.sidecar_pkg.claude_desktop import (
        EMITTED_KEYS,
        READ_ONLY_MARKER,
        read_oauth_candidates,
    )

    registry = Path(__file__).parents[2] / "app/core/registry.json"
    (rule,) = [
        r
        for r in json.loads(registry.read_text(encoding="utf-8"))["providers"]["anthropic"]["rules"]
        if r["type"] == "claude_desktop_oauth"
    ]
    assert rule["fixed_layout"] is True
    assert set(rule["mapping"].values()) == set(EMITTED_KEYS)

    path, _ = desktop
    entry = {"token": "access", "refreshToken": "secret", "expiresAt": 4102444800000}
    path.write_text(json.dumps({cache_name: encrypted({SLOT: entry})}))

    ((tokens, _origin),) = read_oauth_candidates(path)
    assert set(tokens) == {*EMITTED_KEYS, READ_ONLY_MARKER}
    assert "refresh_token" not in tokens
