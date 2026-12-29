"""Rate-limit proxy trust is separate from identity trust, and the bundled proxy
removes client-sent identity headers."""

import ast
from pathlib import Path

import pytest
import yaml

from app.core import security
from app.core.config import Settings, _validate_security_invariants, settings
from app.core.rate_limit import limiter
from app.main import app
from tests.fixtures.test_client import TestClient

ROOT = Path(__file__).resolve().parents[2]
PROXY_IP = "10.0.0.5"
PRIVATE_ROUTE = "/api/v1/system/audit-log"
STRIP = "runway-strip-identity"


def _default_identity_headers() -> set[str]:
    """Every plain header the server reads identity from, at its default.

    FORWARD_AUTH_JWT_HEADER is left out: its value is signature-checked, so a
    client-sent one is worth nothing and the proxy need not strip it.
    """
    configured = {
        field.default
        for name, field in Settings.model_fields.items()
        if name.startswith("FORWARD_AUTH_")
        and name.endswith("_HEADER")
        and name != "FORWARD_AUTH_JWT_HEADER"
    }
    return configured | {security._REMOTE_USER_FALLBACK_HEADER}


def test_identity_header_reads_are_all_accounted_for():
    """A header read added to security.py by any other name must be added to
    `_default_identity_headers` (and so to the proxy middleware)."""
    tree = ast.parse((ROOT / "app/core/security.py").read_text())
    functions = {"resolve_auth", "_identity_from_headers", "_proxy_identity", "_proxy_authorized"}
    reads = {
        ast.unparse(call.args[0])
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name in functions
        for call in ast.walk(node)
        if isinstance(call, ast.Call) and ast.unparse(call.func) == "request.headers.get"
    }
    assert reads == {
        "settings.FORWARD_AUTH_USER_HEADER",
        "settings.FORWARD_AUTH_EMAIL_HEADER",
        "settings.FORWARD_AUTH_GROUPS_HEADER",
        "_REMOTE_USER_FALLBACK_HEADER",
        "settings.FORWARD_AUTH_JWT_HEADER",  # a signed token, verified before use
        "'X-Runway-Dev-Remote'",  # only ever downgrades trust
    }


def test_bundled_router_strips_every_default_identity_header():
    compose = yaml.safe_load((ROOT / "docker-compose.traefik.yml").read_text())
    labels = dict(label.split("=", 1) for label in compose["services"]["runway"]["labels"])
    chain = labels["traefik.http.routers.runway.middlewares"].split(",")
    assert chain[0] == f"{STRIP}@docker"
    prefix = f"traefik.http.middlewares.{STRIP}.headers.customrequestheaders."
    blanked = {
        k.removeprefix(prefix) for k, v in labels.items() if k.startswith(prefix) and v == ""
    }
    assert blanked == _default_identity_headers()


@pytest.fixture
def rate_limit_only(monkeypatch):
    monkeypatch.setattr(settings, "APP_HOST", "0.0.0.0")
    monkeypatch.setattr(settings, "ADMIN_API_KEY", "synthetic-admin-key")
    monkeypatch.setattr(settings, "RATE_LIMIT_PROXY_IPS", PROXY_IP)
    limiter.reset()
    yield TestClient(app, client=(PROXY_IP, 50000))
    limiter.reset()


@pytest.mark.parametrize("header", sorted(_default_identity_headers()))
def test_rate_limit_proxy_cannot_assert_identity(rate_limit_only, header):
    assert rate_limit_only.get(PRIVATE_ROUTE, headers={header: "someone"}).status_code == 403


def test_rate_limit_proxy_gets_403_with_all_identity_headers(rate_limit_only):
    headers = dict.fromkeys(_default_identity_headers(), "someone")
    assert rate_limit_only.get(PRIVATE_ROUTE, headers=headers).status_code == 403
    assert settings.forward_auth_enabled is False


def _session_attempts(client: TestClient, forwarded_for: str, count: int) -> list[int]:
    return [
        client.post(
            "/api/v1/auth/session",
            json={"key": "wrong"},
            headers={"X-Forwarded-For": forwarded_for},
        ).status_code
        for _ in range(count)
    ]


@pytest.mark.parametrize("setting", ["RATE_LIMIT_PROXY_IPS", "TRUSTED_PROXY_IPS"])
def test_forwarded_client_keys_the_rate_limit(rate_limit_only, monkeypatch, setting):
    monkeypatch.setattr(settings, "RATE_LIMIT_PROXY_IPS", "")
    monkeypatch.setattr(settings, setting, PROXY_IP)
    assert settings.forward_auth_enabled is False
    assert _session_attempts(rate_limit_only, "203.0.113.1", 11)[-1] == 429
    assert _session_attempts(rate_limit_only, "203.0.113.2", 1) != [429]


def test_forwarded_client_is_ignored_from_an_unlisted_source(rate_limit_only, monkeypatch):
    monkeypatch.setattr(settings, "RATE_LIMIT_PROXY_IPS", "")
    assert _session_attempts(rate_limit_only, "203.0.113.1", 11)[-1] == 429
    assert _session_attempts(rate_limit_only, "203.0.113.2", 1) == [429]


def test_rate_limit_setting_does_not_satisfy_the_startup_gate(monkeypatch):
    monkeypatch.setenv("CORS_ORIGINS", "https://runway.example.com")
    candidate = Settings(
        APP_HOST="0.0.0.0",
        ADMIN_API_KEY=None,
        TRUSTED_PROXY_IPS="",
        RATE_LIMIT_PROXY_IPS=PROXY_IP,
        DB_ENCRYPTION_KEY="x" * 43 + "=",
        TLS_TERMINATED=True,
    )
    with pytest.raises(RuntimeError, match="ADMIN_API_KEY"):
        _validate_security_invariants(candidate)


def test_identity_trust_still_works_for_a_forward_auth_proxy(rate_limit_only, monkeypatch):
    """Control for the 403 tests above: the same request is authenticated only
    once the proxy IP is trusted and forward-auth is on."""
    headers = {"X-Forwarded-User": "someone"}
    probe = "/api/v1/system/settings"
    assert rate_limit_only.get(probe, headers=headers).json()["is_authenticated"] is False
    monkeypatch.setattr(settings, "TRUSTED_PROXY_IPS", PROXY_IP)
    monkeypatch.setattr(settings, "FORWARD_AUTH_ENABLED", True)
    body = rate_limit_only.get(probe, headers=headers).json()
    assert body["is_authenticated"] is True
    assert body["user_context"] == "someone"
