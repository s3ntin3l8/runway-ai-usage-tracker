"""Shared credential read-model helpers: the server scan and stored token types."""

from app.models.db import CredentialSource
from app.services import token_health
from app.services.credentials import inventory, server_scan
from app.services.credentials.inventory import load_token_types
from app.services.credentials.provider import CredentialMap
from app.services.credentials.server_scan import ServerCredentialScan
from app.services.token_health_status import stored_token_types


def _origin(label: str, key: str) -> dict[str, object]:
    return {
        "source_type": "env",
        "label": label,
        "keys": [key],
        "managed": False,
        "exp": None,
        "rollable": False,
    }


def _source(raw: str | None) -> CredentialSource:
    return CredentialSource(
        provider_id="gemini",
        account_id="alice@example.com",
        source_id="sidecar:a",
        source_type="file",
        source_label="oauth_creds.json",
        token_types_json=raw,
    )


def test_server_scan_returns_origin_and_token_projections(monkeypatch):
    monkeypatch.setattr(server_scan.registry, "get_all_providers", lambda: ["p1", "p2"])
    creds = {
        "p1": CredentialMap(
            {"api_key": "v", "oauth_token": "cfg"},  # pragma: allowlist secret
            sources={"api_key": "server", "oauth_token": "config"},  # pragma: allowlist secret
        ),
        "p2": CredentialMap({}),
    }
    origins = {
        "p1": [_origin("P1_KEY", "api_key"), _origin("P1_UNUSED", "other")],
        "p2": [],
    }
    monkeypatch.setattr(
        server_scan.CredentialProvider,
        "get_credentials",
        staticmethod(lambda provider_id: creds[provider_id]),
    )
    monkeypatch.setattr(
        server_scan.CredentialProvider,
        "server_credential_origins",
        staticmethod(lambda provider_id: origins[provider_id]),
    )

    scan = server_scan.scan_server_credentials()

    assert scan.scanned == {"p1", "p2"}
    assert scan.tokens == {"p1": {"api_key": "v", "oauth_token": "cfg"}}
    found = scan.origins["p1"]
    assert [o["label"] for o in found] == ["P1_KEY", "P1_UNUSED"]
    assert [o["shadowed"] for o in found] == [False, True]


def test_server_scan_keeps_tokens_when_origin_rules_fail(monkeypatch):
    monkeypatch.setattr(server_scan.registry, "get_all_providers", lambda: ["p1"])
    monkeypatch.setattr(
        server_scan.CredentialProvider,
        "get_credentials",
        staticmethod(
            lambda _provider_id: CredentialMap({"api_key": "v"}, sources={"api_key": "server"})
        ),
    )

    def boom(_provider_id: str) -> list[dict[str, object]]:
        raise OSError("unreadable")

    monkeypatch.setattr(
        server_scan.CredentialProvider, "server_credential_origins", staticmethod(boom)
    )

    scan = server_scan.scan_server_credentials()

    assert scan.tokens == {"p1": {"api_key": "v"}}
    assert scan.origins == {}
    assert scan.scanned == set()


def test_server_scan_skips_origins_when_effective_lookup_fails(monkeypatch):
    monkeypatch.setattr(server_scan.registry, "get_all_providers", lambda: ["p1"])
    monkeypatch.setattr(
        server_scan.CredentialProvider,
        "server_credential_origins",
        staticmethod(lambda _provider_id: [_origin("P1_KEY", "api_key")]),
    )

    def boom(_provider_id: str) -> CredentialMap:
        raise RuntimeError("db down")

    monkeypatch.setattr(server_scan.CredentialProvider, "get_credentials", staticmethod(boom))

    assert server_scan.scan_server_credentials() == ServerCredentialScan({}, {}, set())


def test_inventory_scan_wrapper_uses_shared_scan(monkeypatch):
    sentinel = ServerCredentialScan(
        origins={"p1": [{**_origin("P1_KEY", "api_key"), "shadowed": False}]},
        tokens={"p1": {"api_key": "v"}},
        scanned={"p1"},
    )
    monkeypatch.setattr(inventory, "_scan_server_credentials", lambda: sentinel)
    assert inventory.scan_server_credentials() == (sentinel.origins, sentinel.scanned)


def test_token_health_scan_uses_shared_scan(monkeypatch):
    sentinel = ServerCredentialScan(
        origins={},
        tokens={"p1": {"api_key": "v"}},
        scanned={"p1"},
    )
    monkeypatch.setattr(token_health, "_scan_host_credentials", lambda: sentinel)
    assert token_health._scan_server_credentials() == sentinel.tokens


def test_stored_token_types_tolerates_legacy_values():
    assert stored_token_types(_source('["oauth_token", "refresh_token"]')) == [
        "oauth_token",
        "refresh_token",
    ]
    for raw in ("null", "5", '{"a": 1}', "not json", "", None):
        assert stored_token_types(_source(raw)) == []
    assert load_token_types(_source('["oauth_token", 5, null]')) == ["oauth_token"]
