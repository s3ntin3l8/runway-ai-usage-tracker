"""Regression tests for non-ASCII secrets/headers on auth & HMAC paths (#1729)."""

from __future__ import annotations

import os
import tempfile

import httpx
import pytest
from sqlmodel import Session, SQLModel, create_engine

import app.core.sessions as sessions
from app.core.config import settings
from app.core.db import get_session
from app.main import app
from scripts.sidecar_pkg.transport import signing_timestamp
from tests.fixtures.test_client import TestClient


@pytest.fixture
def client(monkeypatch):
    fd, path = tempfile.mkstemp()
    engine = create_engine(f"sqlite:///{path}", connect_args={"check_same_thread": False})
    SQLModel.metadata.create_all(engine)

    monkeypatch.setattr(sessions, "engine", engine)
    monkeypatch.setattr(sessions, "_signer", None)
    monkeypatch.setattr(settings, "ADMIN_API_KEY", "admin-secret")
    monkeypatch.setattr(settings, "APP_HOST", "0.0.0.0")
    monkeypatch.setattr(settings, "TLS_TERMINATED", False)
    monkeypatch.setattr(settings, "INGEST_API_KEY", "test-ingest-key-non-ascii")

    session = Session(engine)
    app.dependency_overrides[get_session] = lambda: session
    yield TestClient(app)
    app.dependency_overrides.clear()
    session.close()
    engine.dispose()
    os.close(fd)
    if os.path.exists(path):
        os.remove(path)


def test_non_ascii_admin_key_header_on_audit_log_returns_403(client):
    headers = httpx.Headers([(b"x-admin-key", "ä".encode("latin-1"))])
    r = client.get("/api/v1/system/audit-log", headers=headers)
    assert r.status_code == 403


def test_non_ascii_admin_key_header_on_settings_returns_200_unauthenticated(client):
    headers = httpx.Headers([(b"x-admin-key", "ä".encode("latin-1"))])
    r = client.get("/api/v1/system/settings", headers=headers)
    assert r.status_code == 200
    assert r.json()["is_authenticated"] is False


def test_non_ascii_session_key_returns_403(client):
    r = client.post("/api/v1/auth/session", json={"key": "ä"})
    assert r.status_code == 403


def test_lone_surrogate_session_key_returns_403(client):
    # JSON can carry a lone surrogate that a strict UTF-8 encode rejects.
    r = client.post(
        "/api/v1/auth/session",
        content=b'{"key": "\\ud800"}',
        headers={"Content-Type": "application/json"},
    )
    assert r.status_code == 403


@pytest.mark.parametrize("charset", ["utf-8", "latin-1"])
def test_matching_non_ascii_admin_key_header_is_accepted(client, monkeypatch, charset):
    monkeypatch.setattr(settings, "ADMIN_API_KEY", "geheim-ä")
    headers = httpx.Headers([(b"x-admin-key", "geheim-ä".encode(charset))])
    assert client.get("/api/v1/system/audit-log", headers=headers).status_code == 200

    wrong = httpx.Headers([(b"x-admin-key", "geheim-ö".encode(charset))])
    assert client.get("/api/v1/system/audit-log", headers=wrong).status_code == 403


def test_matching_non_ascii_admin_key_on_session_returns_200(client, monkeypatch):
    monkeypatch.setattr(settings, "ADMIN_API_KEY", "geheim-ä")
    r = client.post("/api/v1/auth/session", json={"key": "geheim-ä"})
    assert r.status_code == 200
    assert r.json() == {"is_authenticated": True}


def test_non_ascii_signature_on_fleet_ingest_returns_401(client):
    headers = httpx.Headers(
        [
            (b"x-signature", "ä".encode("latin-1")),
            (b"x-timestamp", signing_timestamp().encode("ascii")),
        ]
    )
    r = client.post("/api/v1/fleet/ingest", content=b"{}", headers=headers)
    assert r.status_code == 401


def test_non_ascii_signature_on_fleet_config_returns_401(client):
    headers = httpx.Headers(
        [
            (b"x-signature", "ä".encode("latin-1")),
            (b"x-timestamp", signing_timestamp().encode("ascii")),
        ]
    )
    r = client.get("/api/v1/fleet/config", headers=headers)
    assert r.status_code == 401
