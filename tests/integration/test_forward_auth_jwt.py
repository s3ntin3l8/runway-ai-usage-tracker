"""The signed identity token from an Authentik forward-auth proxy.

With FORWARD_AUTH_JWT_SECRET set, proxy identity comes only from a verified
token. Exercised through the app with plain identity headers present.
"""

import base64
import hashlib
import hmac
import json
import logging
import os
import subprocess
import sys
import time
from pathlib import Path

import jwt
import pytest
from pydantic import SecretStr
from sqlmodel import Session, SQLModel, create_engine, select

import app.core.sessions as sessions
from app.core import forward_auth_jwt
from app.core.config import Settings, _validate_security_invariants, settings
from app.core.db import get_session
from app.main import app
from app.models.db import AuditLog
from tests.fixtures.test_client import TestClient

ROOT = Path(__file__).resolve().parents[2]
PROXY_IP = "10.0.0.5"
PRIVATE_ROUTE = "/api/v1/system/audit-log"
PROBE = "/api/v1/system/settings"
SECRET = "synthetic-client-secret-0123456789abcdef"  # pragma: allowlist secret
ISSUER = "https://auth.example.com/application/o/runway/"
AUDIENCE = "synthetic-client-id"
# Names someone else in every header the check must ignore.
SPOOFED = {
    "X-authentik-username": "mallory",
    "X-authentik-email": "mallory@example.com",
    "X-authentik-groups": "admins",
    "X-Forwarded-User": "mallory",
    "X-Forwarded-Groups": "admins",
    "Remote-User": "mallory",
}
ENV = {
    "TRUSTED_PROXY_IPS": PROXY_IP,
    "FORWARD_AUTH_ENABLED": "true",
    "FORWARD_AUTH_JWT_SECRET": SECRET,
    "FORWARD_AUTH_JWT_ISSUER": ISSUER,
    "FORWARD_AUTH_JWT_AUDIENCE": AUDIENCE,
}
AUTH_VARS = (
    "TRUSTED_PROXY_IPS",
    "FORWARD_AUTH_ENABLED",
    "FORWARD_AUTH_USER_HEADER",
    "FORWARD_AUTH_EMAIL_HEADER",
    "FORWARD_AUTH_GROUPS_HEADER",
    "FORWARD_AUTH_ALLOWED_USERS",
    "FORWARD_AUTH_ALLOWED_GROUPS",
    "FORWARD_AUTH_JWT_SECRET",
    "FORWARD_AUTH_JWT_ISSUER",
    "FORWARD_AUTH_JWT_AUDIENCE",
    "FORWARD_AUTH_JWT_HEADER",
)


@pytest.fixture(autouse=True)
def db(tmp_path, monkeypatch):
    forward_auth_jwt._last_logged.clear()
    engine = create_engine(
        f"sqlite:///{tmp_path / 'auth.db'}", connect_args={"check_same_thread": False}
    )
    SQLModel.metadata.create_all(engine)
    # sessions.py keeps SESSION_SECRET through its own engine and caches the signer.
    monkeypatch.setattr(sessions, "engine", engine)
    monkeypatch.setattr(sessions, "_signer", None)
    with Session(engine) as session:
        monkeypatch.setitem(app.dependency_overrides, get_session, lambda: session)
        yield session
    engine.dispose()


def _parse(monkeypatch, env: dict[str, str]) -> Settings:
    for name in AUTH_VARS:
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    return Settings(_env_file=None)


def _client(monkeypatch, env: dict[str, str] | None = None, client_ip: str = PROXY_IP):
    parsed = _parse(monkeypatch, {**ENV, **(env or {})})
    for name in AUTH_VARS:
        monkeypatch.setattr(settings, name, getattr(parsed, name))
    monkeypatch.setattr(settings, "APP_HOST", "0.0.0.0")
    monkeypatch.setattr(settings, "ADMIN_API_KEY", "synthetic-admin-key")
    monkeypatch.setattr(settings, "TLS_TERMINATED", False)  # plain-http test cookie
    return TestClient(app, client=(client_ip, 50000))


def _claims(**changes) -> dict:
    claims = {
        "iss": ISSUER,
        "aud": AUDIENCE,
        "exp": int(time.time()) + 300,
        "iat": int(time.time()),
        "preferred_username": "alice",
        "email": "alice@example.com",
        "groups": ["admins", "Runway, Ops"],
    }
    claims.update(changes)
    return {k: v for k, v in claims.items() if v is not None}


def _token(claims: dict | None = None, key: str = SECRET, algorithm: str = "HS256") -> str:
    return jwt.encode(claims or _claims(), key, algorithm=algorithm)


def _raw_token(header: str, payload: str, key: str | None = SECRET) -> str:
    """A token from raw JSON text, for shapes the library refuses to encode."""

    def b64(data: bytes) -> str:
        return base64.urlsafe_b64encode(data).rstrip(b"=").decode()

    signed = f"{b64(header.encode())}.{b64(payload.encode())}"
    signature = b64(hmac.new(key.encode(), signed.encode(), hashlib.sha256).digest()) if key else ""
    return f"{signed}.{signature}"


def _headers(token: str | None, name: str = "X-authentik-jwt") -> dict[str, str]:
    return {**SPOOFED, **({name: token} if token is not None else {})}


def _assert_refused(client: TestClient, headers: dict[str, str]) -> None:
    body = client.get(PROBE, headers=headers).json()
    assert body["is_authenticated"] is False
    assert body["user_context"] is None
    assert client.get(PRIVATE_ROUTE, headers=headers).status_code == 403


def test_valid_token_is_accepted(monkeypatch):
    client = _client(monkeypatch)
    headers = _headers(_token())
    body = client.get(PROBE, headers=headers).json()
    assert body["is_authenticated"] is True
    assert body["user_context"] == "alice"
    assert client.get(PRIVATE_ROUTE, headers=headers).status_code == 200


def test_audit_actor_and_metadata_come_from_the_claims(monkeypatch, db):
    client = _client(monkeypatch)
    response = client.post("/api/v1/auth/revoke-all", headers=_headers(_token()))
    assert response.status_code == 204, response.text
    row = db.exec(select(AuditLog)).one()
    assert (row.actor, row.actor_type) == ("alice", "proxy")
    assert json.loads(row.actor_meta_json) == {
        "email": "alice@example.com",
        "groups": "admins|Runway, Ops",
    }
    assert "mallory" not in row.actor_meta_json


@pytest.mark.parametrize(
    "token",
    [
        pytest.param(None, id="missing"),
        pytest.param("not-a-token", id="malformed"),
        pytest.param(_token(key="another-client-secret-0123456789abcdef"), id="wrong-secret"),
        pytest.param(_token(_claims(iss="https://evil.example.com/")), id="wrong-issuer"),
        pytest.param(_token(_claims(iss=ISSUER.rstrip("/"))), id="issuer-without-slash"),
        pytest.param(_token(_claims(aud="other-client")), id="wrong-audience"),
        pytest.param(_token(_claims(exp=int(time.time()) - 120)), id="expired"),
        pytest.param(_token(_claims(exp=None)), id="no-exp"),
        pytest.param(_token(_claims(iss=None)), id="no-iss"),
        pytest.param(_token(_claims(aud=None)), id="no-aud"),
        pytest.param(_token(_claims(preferred_username=None)), id="no-username"),
        pytest.param(_token(_claims(preferred_username="")), id="empty-username"),
        pytest.param(_token(algorithm="HS384"), id="hs384"),
        pytest.param(_token(algorithm="HS512"), id="hs512"),
        pytest.param(_raw_token('{"alg":"none"}', json.dumps(_claims()), None), id="alg-none"),
        pytest.param(_raw_token('{"alg":"RS256"}', json.dumps(_claims())), id="alg-rs256"),
        pytest.param(_raw_token("[" * 3000, "{}"), id="deeply-nested-header"),
    ],
)
def test_unacceptable_token_grants_nothing(monkeypatch, token):
    _assert_refused(_client(monkeypatch), _headers(token))


def test_expiry_allows_a_little_clock_skew(monkeypatch):
    client = _client(monkeypatch)
    headers = _headers(_token(_claims(exp=int(time.time()) - 30)))
    assert client.get(PRIVATE_ROUTE, headers=headers).status_code == 200


def test_valid_token_from_an_untrusted_ip_grants_nothing(monkeypatch):
    client = _client(monkeypatch, client_ip="10.0.0.99")
    _assert_refused(client, _headers(_token()))


def test_token_header_name_is_configurable(monkeypatch):
    client = _client(monkeypatch, {"FORWARD_AUTH_JWT_HEADER": "X-Id-Token"})
    good = _headers(_token(), name="X-Id-Token")
    assert client.get(PRIVATE_ROUTE, headers=good).status_code == 200
    _assert_refused(client, _headers(_token()))


@pytest.mark.parametrize(
    ("env", "claims", "allowed"),
    [
        ({"FORWARD_AUTH_ALLOWED_GROUPS": "admins"}, {"groups": ["admins"]}, True),
        # The plain header claims "admins"; only the claim is judged.
        ({"FORWARD_AUTH_ALLOWED_GROUPS": "admins"}, {"groups": ["users"]}, False),
        ({"FORWARD_AUTH_ALLOWED_GROUPS": "admins"}, {"groups": "admins"}, False),
        # A claimed group is one name, never split on the header delimiters.
        ({"FORWARD_AUTH_ALLOWED_GROUPS": "admins"}, {"groups": ["not admins"]}, False),
        ({"FORWARD_AUTH_ALLOWED_USERS": "alice"}, {}, True),
        ({"FORWARD_AUTH_ALLOWED_USERS": "mallory"}, {}, False),
    ],
)
def test_allow_lists_are_judged_by_the_claims(monkeypatch, env, claims, allowed):
    client = _client(monkeypatch, env)
    headers = _headers(_token(_claims(**claims)))
    if allowed:
        assert client.get(PRIVATE_ROUTE, headers=headers).status_code == 200
    else:
        _assert_refused(client, headers)


def test_admin_key_and_session_cookie_work_when_the_token_is_refused(monkeypatch):
    client = _client(monkeypatch)
    headers = _headers("not-a-token")
    keyed = {**headers, "X-Admin-Key": "synthetic-admin-key"}
    assert client.get(PRIVATE_ROUTE, headers=keyed).status_code == 200

    signed_in = client.post(
        "/api/v1/auth/session", json={"key": "synthetic-admin-key"}, headers=headers
    )
    assert signed_in.status_code == 200, signed_in.text
    cookie = {**headers, "Cookie": f"runway_session={signed_in.cookies['runway_session']}"}
    assert client.get(PRIVATE_ROUTE, headers=cookie).status_code == 200


def test_refusals_are_logged_without_the_token_and_throttled(monkeypatch, caplog):
    client = _client(monkeypatch)
    token = _token(_claims(aud="other-client"))
    with caplog.at_level(logging.DEBUG):
        for _ in range(5):
            client.get(PRIVATE_ROUTE, headers=_headers(token))
    refusals = [r for r in caplog.records if "token refused" in r.getMessage()]
    assert [r.getMessage() for r in refusals] == [
        "Forward-auth token refused: InvalidAudienceError"
    ]
    for part in [SECRET, *token.split(".")]:
        assert part not in caplog.text


def test_secret_is_not_exposed(monkeypatch):
    client = _client(monkeypatch)
    for headers in (_headers(_token()), _headers(None)):
        assert SECRET not in client.get(PROBE, headers=headers).text
    assert SECRET not in repr(_parse(monkeypatch, ENV))


def test_unset_settings_keep_trusting_the_plain_headers(monkeypatch):
    client = _client(monkeypatch, {"FORWARD_AUTH_JWT_SECRET": ""})
    body = client.get(PROBE, headers={"X-Forwarded-User": "bob"}).json()
    assert body["user_context"] == "bob"


INCOMPLETE = [
    pytest.param({"FORWARD_AUTH_JWT_ISSUER": ""}, "FORWARD_AUTH_JWT_ISSUER", id="no-issuer"),
    pytest.param({"FORWARD_AUTH_JWT_AUDIENCE": " "}, "FORWARD_AUTH_JWT_AUDIENCE", id="no-aud"),
    pytest.param({"FORWARD_AUTH_ENABLED": "false"}, "forward-auth", id="forward-auth-off"),
    pytest.param({"FORWARD_AUTH_ENABLED": ""}, "forward-auth", id="forward-auth-not-inferred"),
    pytest.param({"TRUSTED_PROXY_IPS": ""}, "forward-auth", id="no-proxy"),
    pytest.param(
        {"FORWARD_AUTH_JWT_SECRET": "s" * 31},  # pragma: allowlist secret
        "at least 32",
        id="short-secret",
    ),
]


@pytest.mark.parametrize(("changes", "message"), INCOMPLETE)
def test_incomplete_configuration_refuses_to_start(monkeypatch, changes, message):
    candidate = _parse(monkeypatch, {**ENV, **changes})
    with pytest.raises(RuntimeError, match=message) as error:
        _validate_security_invariants(candidate)
    secret = candidate.FORWARD_AUTH_JWT_SECRET
    assert isinstance(secret, SecretStr)
    assert secret.get_secret_value() not in str(error.value)


def test_complete_configuration_starts(monkeypatch):
    _validate_security_invariants(_parse(monkeypatch, ENV))


@pytest.mark.parametrize(("changes", "message"), INCOMPLETE)
def test_server_start_fails_with_the_message(tmp_path, changes, message):
    env = {k: v for k, v in os.environ.items() if k not in AUTH_VARS}
    env.update(PYTHONPATH=str(ROOT), RUNWAY_CONFIG_DIR=str(tmp_path), APP_HOST="127.0.0.1")
    env.update(ADMIN_API_KEY="", **{**ENV, **changes})
    result = subprocess.run(
        [sys.executable, "-c", "import app.core.config"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode != 0
    assert message in result.stderr
    secret = env["FORWARD_AUTH_JWT_SECRET"]
    assert secret not in result.stderr
