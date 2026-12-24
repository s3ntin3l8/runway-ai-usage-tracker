"""Identity headers are honoured only when forward-auth is in effect.

Settings are parsed from real environment variables and then exercised through
the app, the startup gate and the config module's import.
"""

import logging
import os
import subprocess
import sys
from pathlib import Path

import pytest
from sqlmodel import Session, SQLModel, create_engine

from app.core.config import Settings, _validate_security_invariants, settings
from app.core.db import get_session
from app.main import app
from tests.fixtures.test_client import TestClient

ROOT = Path(__file__).resolve().parents[2]
PROXY_IP = "10.0.0.5"
PRIVATE_ROUTE = "/api/v1/system/audit-log"
PROBE = "/api/v1/system/settings"
AUTH_VARS = (
    "TRUSTED_PROXY_IPS",
    "FORWARD_AUTH_ENABLED",
    "FORWARD_AUTH_USER_HEADER",
    "FORWARD_AUTH_EMAIL_HEADER",
    "FORWARD_AUTH_GROUPS_HEADER",
    "FORWARD_AUTH_ALLOWED_USERS",
    "FORWARD_AUTH_ALLOWED_GROUPS",
)


@pytest.fixture(autouse=True)
def audit_db(tmp_path, monkeypatch):
    """A database for the private route the requests below are probed with."""
    engine = create_engine(
        f"sqlite:///{tmp_path / 'auth.db'}", connect_args={"check_same_thread": False}
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        monkeypatch.setitem(app.dependency_overrides, get_session, lambda: session)
        yield
    engine.dispose()


def _parse(monkeypatch, env: dict[str, str]) -> Settings:
    for name in AUTH_VARS:
        monkeypatch.delenv(name, raising=False)
    for name, value in {"TRUSTED_PROXY_IPS": PROXY_IP, **env}.items():
        monkeypatch.setenv(name, value)
    return Settings(_env_file=None)


def _client(monkeypatch, env: dict[str, str]) -> TestClient:
    parsed = _parse(monkeypatch, env)
    for name in AUTH_VARS:
        monkeypatch.setattr(settings, name, getattr(parsed, name))
    monkeypatch.setattr(settings, "APP_HOST", "0.0.0.0")
    monkeypatch.setattr(settings, "ADMIN_API_KEY", "synthetic-admin-key")
    return TestClient(app, client=(PROXY_IP, 50000))


HONOURED = [
    ({"FORWARD_AUTH_ENABLED": "true"}, {"X-Forwarded-User": "alice"}),
    ({"FORWARD_AUTH_ENABLED": "true"}, {"Remote-User": "alice"}),
    (
        {"FORWARD_AUTH_ENABLED": "true", "FORWARD_AUTH_USER_HEADER": "x-forwarded-user"},
        {"Remote-User": "alice"},
    ),
    ({"FORWARD_AUTH_USER_HEADER": "X-authentik-username"}, {"X-authentik-username": "alice"}),
    ({"FORWARD_AUTH_ALLOWED_USERS": "alice"}, {"X-Forwarded-User": "alice"}),
    (
        {"FORWARD_AUTH_ALLOWED_GROUPS": "admins"},
        {"X-Forwarded-User": "alice", "X-Forwarded-Groups": "admins"},
    ),
    (
        {"FORWARD_AUTH_ENABLED": "", "FORWARD_AUTH_ALLOWED_USERS": "alice"},
        {"X-Forwarded-User": "alice"},
    ),
]

IGNORED = [
    ({}, {"X-Forwarded-User": "alice"}),
    ({}, {"Remote-User": "alice"}),
    ({"FORWARD_AUTH_ENABLED": "false"}, {"X-Forwarded-User": "alice"}),
    (
        {"FORWARD_AUTH_ENABLED": "false", "FORWARD_AUTH_USER_HEADER": "X-authentik-username"},
        {"X-authentik-username": "alice"},
    ),
    (
        {"FORWARD_AUTH_ENABLED": "false", "FORWARD_AUTH_ALLOWED_USERS": "alice"},
        {"X-Forwarded-User": "alice"},
    ),
    ({"FORWARD_AUTH_ENABLED": "  "}, {"X-Forwarded-User": "alice"}),
    ({"FORWARD_AUTH_USER_HEADER": "x-forwarded-user"}, {"X-Forwarded-User": "alice"}),
    ({"FORWARD_AUTH_USER_HEADER": ""}, {"X-Forwarded-User": "alice"}),
    ({"FORWARD_AUTH_ALLOWED_USERS": " , "}, {"X-Forwarded-User": "alice"}),
    (
        {"FORWARD_AUTH_EMAIL_HEADER": "X-Email", "FORWARD_AUTH_GROUPS_HEADER": "X-Groups"},
        {"X-Forwarded-User": "alice"},
    ),
]


@pytest.mark.parametrize(("env", "headers"), HONOURED)
def test_identity_headers_are_honoured(monkeypatch, env, headers):
    client = _client(monkeypatch, env)
    body = client.get(PROBE, headers=headers).json()
    assert body["is_authenticated"] is True
    assert body["user_context"] == "alice"
    assert "forward_auth" in body["auth_methods"]
    assert client.get(PRIVATE_ROUTE, headers=headers).status_code == 200


@pytest.mark.parametrize(("env", "headers"), IGNORED)
def test_identity_headers_are_ignored(monkeypatch, env, headers):
    client = _client(monkeypatch, env)
    body = client.get(PROBE, headers=headers).json()
    assert body["is_authenticated"] is False
    assert body["user_context"] is None
    assert body["auth_methods"] == ["admin_key"]
    assert client.get(PRIVATE_ROUTE, headers=headers).status_code == 403


def _candidate(monkeypatch, env: dict[str, str], admin_key: str | None = None) -> Settings:
    monkeypatch.setenv("CORS_ORIGINS", "https://runway.example.com")
    return _parse(monkeypatch, env).model_copy(
        update={
            "APP_HOST": "0.0.0.0",
            "ADMIN_API_KEY": admin_key,
            "DB_ENCRYPTION_KEY": "fernet-key-placeholder",
            "TLS_TERMINATED": True,
        }
    )


@pytest.mark.parametrize(
    "env",
    [
        {"FORWARD_AUTH_ENABLED": "true"},
        # Custom header names with no explicit switch keep working.
        {"FORWARD_AUTH_USER_HEADER": "X-authentik-username"},
        {"FORWARD_AUTH_ALLOWED_USERS": "alice"},
        {"FORWARD_AUTH_ALLOWED_GROUPS": "admins"},
    ],
)
def test_startup_gate_accepts_forward_auth_without_a_key(monkeypatch, env):
    _validate_security_invariants(_candidate(monkeypatch, env))


@pytest.mark.parametrize(
    "env",
    [
        {},
        {"FORWARD_AUTH_ENABLED": "false", "FORWARD_AUTH_USER_HEADER": "X-authentik-username"},
        {"FORWARD_AUTH_ENABLED": "true", "TRUSTED_PROXY_IPS": ""},
    ],
)
def test_startup_gate_refuses_without_forward_auth_or_key(monkeypatch, env):
    with pytest.raises(RuntimeError) as error:
        _validate_security_invariants(_candidate(monkeypatch, env))
    assert "ADMIN_API_KEY" in str(error.value)
    assert "FORWARD_AUTH_ENABLED=true" in str(error.value)


def test_startup_gate_accepts_a_key_without_forward_auth(monkeypatch):
    _validate_security_invariants(_candidate(monkeypatch, {}, admin_key="synthetic-admin-key"))


def _start(tmp_path: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    """Import the config module the way a server start does."""
    base = {k: v for k, v in os.environ.items() if k not in AUTH_VARS}
    base.update(
        PYTHONPATH=str(ROOT),
        RUNWAY_CONFIG_DIR=str(tmp_path),
        APP_HOST="127.0.0.1",
        ADMIN_API_KEY="",
        **env,
    )
    return subprocess.run(
        [sys.executable, "-c", "import app.core.config"],
        cwd=tmp_path,
        env=base,
        capture_output=True,
        text=True,
        check=False,
    )


def test_start_warns_once_when_proxy_ips_grant_no_sign_in(tmp_path):
    result = _start(tmp_path, {"TRUSTED_PROXY_IPS": PROXY_IP})
    assert result.returncode == 0, result.stderr
    assert result.stderr.count("forward-auth is not in effect") == 1
    assert "FORWARD_AUTH_ENABLED=true" in result.stderr
    assert "RATE_LIMIT_PROXY_IPS" in result.stderr


@pytest.mark.parametrize(
    "env",
    [{}, {"TRUSTED_PROXY_IPS": PROXY_IP, "FORWARD_AUTH_ENABLED": "true"}],
)
def test_start_does_not_warn_otherwise(tmp_path, env):
    result = _start(tmp_path, env)
    assert result.returncode == 0, result.stderr
    assert "forward-auth is not in effect" not in result.stderr


def test_requests_do_not_log_the_warning(monkeypatch, caplog):
    client = _client(monkeypatch, {})
    with caplog.at_level(logging.WARNING):
        client.get(PRIVATE_ROUTE, headers={"X-Forwarded-User": "alice"})
    assert "forward-auth" not in caplog.text
