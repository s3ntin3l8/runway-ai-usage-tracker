"""Shared helpers and fixtures for the local card ingest integration tests."""

import hashlib
import hmac
import json

import pytest
from sqlmodel import Session, SQLModel, create_engine
from sqlmodel.pool import StaticPool

from app.core.db import get_session
from app.main import app
from app.services.pricing_seed import seed_pricing_table
from scripts.sidecar_pkg.transport import signing_timestamp
from tests.fixtures.test_client import TestClient

TEST_KEY = "test-local-card-ingest-key"


@pytest.fixture(name="session")
def session_fixture():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as s:
        seed_pricing_table(s)
        app.dependency_overrides[get_session] = lambda: s
        yield s
        app.dependency_overrides.pop(get_session, None)


def _signed(payload: dict, key: str = TEST_KEY) -> tuple[bytes, dict]:
    body = json.dumps(payload, separators=(",", ":")).encode()
    ts = signing_timestamp()
    sig = hmac.new(key.encode(), ts.encode() + body, hashlib.sha256).hexdigest()
    return body, {"X-Signature": sig, "X-Timestamp": ts}


def _ingest(client: TestClient, payload: dict) -> dict:
    body, headers = _signed(payload)
    r = client.post("/api/v1/fleet/ingest", content=body, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()
