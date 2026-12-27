"""Integration tests for the session-cookie auth endpoints (issue #92/#100/#103)."""

import os
import tempfile

import pytest
from cryptography.fernet import Fernet
from sqlmodel import Session, SQLModel, create_engine, select

import app.core.sessions as sessions
from app.core.config import settings
from app.core.db import get_session
from app.core.encryption import EncryptionService
from app.main import app
from app.models.db import AuditLog, SystemConfig
from tests.fixtures.test_client import TestClient


@pytest.fixture
def client(monkeypatch):
    fd, path = tempfile.mkstemp()
    engine = create_engine(f"sqlite:///{path}", connect_args={"check_same_thread": False})
    SQLModel.metadata.create_all(engine)

    # sessions.py reads/writes SESSION_SECRET via its own engine — point it at
    # the temp DB and reset the cached signer so the test is isolated.
    monkeypatch.setattr(sessions, "engine", engine)
    monkeypatch.setattr(sessions, "_signer", None)
    # Require auth, and bind non-localhost so the localhost bypass doesn't mask
    # the cookie path we're exercising.
    monkeypatch.setattr(settings, "ADMIN_API_KEY", "admin-secret")
    monkeypatch.setattr(settings, "APP_HOST", "0.0.0.0")
    # The dev .env may set TLS_TERMINATED=1, which marks the cookie Secure so
    # the http TestClient won't echo it back. Force the plain-http case here.
    monkeypatch.setattr(settings, "TLS_TERMINATED", False)

    session = Session(engine)

    def _override():
        return session

    app.dependency_overrides[get_session] = _override
    yield TestClient(app), engine
    app.dependency_overrides.clear()
    session.close()
    engine.dispose()
    os.close(fd)
    if os.path.exists(path):
        os.remove(path)


def test_login_sets_cookie_and_authenticates(client):
    c, _ = client
    assert c.get("/api/v1/system/settings").json()["is_authenticated"] is False

    r = c.post("/api/v1/auth/session", json={"key": "admin-secret", "remember": False})
    assert r.status_code == 200
    assert r.json() == {"is_authenticated": True}

    set_cookie = r.headers.get("set-cookie", "").lower()
    assert "runway_session=" in set_cookie
    assert "httponly" in set_cookie
    assert "samesite=strict" in set_cookie
    assert "max-age=43200" in set_cookie  # 12h default

    # The cookie is now in the client jar → the probe reports authenticated.
    assert c.get("/api/v1/system/settings").json()["is_authenticated"] is True


def test_remember_me_uses_longer_max_age(client):
    c, _ = client
    r = c.post("/api/v1/auth/session", json={"key": "admin-secret", "remember": True})
    assert "max-age=2592000" in r.headers.get("set-cookie", "").lower()  # 30d


def test_login_rejects_bad_key(client):
    c, _ = client
    r = c.post("/api/v1/auth/session", json={"key": "wrong"})
    assert r.status_code == 403
    assert "set-cookie" not in r.headers
    assert c.get("/api/v1/system/settings").json()["is_authenticated"] is False


def test_logout_clears_cookie(client):
    c, _ = client
    c.post("/api/v1/auth/session", json={"key": "admin-secret"})
    assert c.get("/api/v1/system/settings").json()["is_authenticated"] is True

    assert c.post("/api/v1/auth/logout").status_code == 204
    assert c.get("/api/v1/system/settings").json()["is_authenticated"] is False


def test_session_cookie_authorizes_mutation_and_records_audit(client):
    c, engine = client
    c.post("/api/v1/auth/session", json={"key": "admin-secret"})

    # A mutating admin endpoint accepts the cookie — no X-Admin-Key header.
    assert c.post("/api/v1/auth/revoke-all").status_code == 204

    with Session(engine) as s:
        rows = s.exec(select(AuditLog).where(AuditLog.action == "auth.revoke_all")).all()
    assert rows, "revoke-all should write an audit row"
    assert rows[0].actor_type == "session"
    assert rows[0].actor == "session"


def test_revoke_all_invalidates_existing_sessions(client):
    c, _ = client
    c.post("/api/v1/auth/session", json={"key": "admin-secret"})
    assert c.get("/api/v1/system/settings").json()["is_authenticated"] is True

    assert c.post("/api/v1/auth/revoke-all").status_code == 204
    # Same cookie no longer verifies after the secret rotation.
    assert c.get("/api/v1/system/settings").json()["is_authenticated"] is False


def test_admin_key_header_still_works(client):
    """Backwards-compat: API/script clients keep using X-Admin-Key."""
    c, _ = client
    r = c.get("/api/v1/system/settings", headers={"X-Admin-Key": "admin-secret"})
    assert r.json()["is_authenticated"] is True


def test_auth_methods_omits_forward_auth_when_unconfigured(client):
    c, _ = client
    assert c.get("/api/v1/system/settings").json()["auth_methods"] == ["admin_key"]


def test_forward_auth_via_authentik_headers(client, monkeypatch):
    """A trusted-proxy deployment pointed at Authentik's native outpost
    headers authenticates without the browser ever seeing the admin key."""
    c, _ = client
    monkeypatch.setattr(settings, "TRUSTED_PROXY_IPS", "testclient")
    monkeypatch.setattr(settings, "FORWARD_AUTH_USER_HEADER", "X-authentik-username")
    monkeypatch.setattr(settings, "FORWARD_AUTH_EMAIL_HEADER", "X-authentik-email")
    monkeypatch.setattr(settings, "FORWARD_AUTH_GROUPS_HEADER", "X-authentik-groups")

    r = c.get(
        "/api/v1/system/settings",
        headers={"X-authentik-username": "bjorn", "X-authentik-email": "bjorn@example.com"},
    )
    body = r.json()
    assert body["is_authenticated"] is True
    assert body["user_context"] == "bjorn"
    assert "forward_auth" in body["auth_methods"]

    # And the same headers authorize a mutating admin endpoint.
    assert (
        c.post(
            "/api/v1/auth/revoke-all",
            headers={"X-authentik-username": "bjorn", "X-authentik-email": "bjorn@example.com"},
        ).status_code
        == 204
    )


def test_forward_auth_allowed_groups_denies_unmatched_user(client, monkeypatch):
    c, _ = client
    monkeypatch.setattr(settings, "TRUSTED_PROXY_IPS", "testclient")
    monkeypatch.setattr(settings, "FORWARD_AUTH_ALLOWED_GROUPS", "runway-admins")

    r = c.get(
        "/api/v1/system/settings",
        headers={"X-Forwarded-User": "mallory", "X-Forwarded-Groups": "everyone"},
    )
    assert r.json()["is_authenticated"] is False


def _use_db_key(monkeypatch, key):
    """Restart sessions.py as if the server had been booted with ``key``."""
    service = EncryptionService(key=key)
    if key is None:
        # The constructor falls back to the configured key; force "no key".
        service._fernet = None
    monkeypatch.setattr(sessions, "encryption_service", service)
    monkeypatch.setattr(sessions, "_signer", None)


@pytest.mark.parametrize("key_removed", [False, True], ids=["replaced", "removed"])
def test_login_recovers_after_db_encryption_key_change(client, monkeypatch, caplog, key_removed):
    c, engine = client
    _use_db_key(monkeypatch, Fernet.generate_key().decode())
    assert c.post("/api/v1/auth/session", json={"key": "admin-secret"}).status_code == 200
    old_cookie = c.cookies["runway_session"]
    with Session(engine) as s:
        old_ciphertext = s.exec(select(SystemConfig)).one().session_secret_encrypted

    _use_db_key(monkeypatch, None if key_removed else Fernet.generate_key().decode())

    # The leftover cookie no longer authenticates, and does not break the header path.
    assert c.get("/api/v1/system/app-config").status_code == 403
    r = c.get("/api/v1/system/app-config", headers={"X-Admin-Key": "admin-secret"})
    assert r.status_code == 200
    assert "session secret is unreadable" in caplog.text
    assert old_ciphertext not in caplog.text

    assert c.post("/api/v1/auth/session", json={"key": "admin-secret"}).status_code == 200
    assert c.get("/api/v1/system/app-config").status_code == 200

    c.cookies.clear()
    c.cookies.set("runway_session", old_cookie)
    assert c.get("/api/v1/system/app-config").status_code == 403


def test_login_after_key_change_with_stale_cookie(client, monkeypatch):
    """Signing in is the first request after the restart, old cookie attached."""
    c, _ = client
    _use_db_key(monkeypatch, Fernet.generate_key().decode())
    c.post("/api/v1/auth/session", json={"key": "admin-secret"})
    _use_db_key(monkeypatch, Fernet.generate_key().decode())

    assert c.post("/api/v1/auth/session", json={"key": "admin-secret"}).status_code == 200
    assert c.get("/api/v1/system/app-config").status_code == 200
