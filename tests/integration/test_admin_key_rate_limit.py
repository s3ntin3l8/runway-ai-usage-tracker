"""Integration tests for rate-limiting failed X-Admin-Key attempts (#1730)."""

from __future__ import annotations

import asyncio

import httpx
import pytest
from sqlmodel import Session, SQLModel, create_engine
from sqlmodel.pool import StaticPool

from app.core.config import settings
from app.core.db import get_session
from app.main import app
from tests.fixtures.test_client import TestClient

ADMIN_KEY = "admin-rate-limit-secret"


@pytest.fixture
def session():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as s:
        app.dependency_overrides[get_session] = lambda: s
        yield s
        app.dependency_overrides.clear()


@pytest.fixture(autouse=True)
def _network_auth(monkeypatch):
    for module in ("app.core.config", "app.core.security"):
        monkeypatch.setattr(f"{module}.settings.APP_HOST", "0.0.0.0")
        monkeypatch.setattr(f"{module}.settings.ADMIN_API_KEY", ADMIN_KEY)


def test_repeated_bad_header_keys_reach_429(session):
    client = TestClient(app, client=("203.0.113.10", 40000))
    statuses = [
        client.get("/api/v1/system/audit-log", headers={"X-Admin-Key": f"bad-{i}"}).status_code
        for i in range(12)
    ]
    assert statuses[:10] == [403] * 10
    assert statuses[10:] == [429, 429]


def test_successful_and_keyless_requests_are_not_counted(session):
    client = TestClient(app, client=("203.0.113.11", 40000))
    # Many successful requests and keyless requests must never exhaust the failure quota.
    for _ in range(15):
        assert (
            client.get("/api/v1/system/audit-log", headers={"X-Admin-Key": ADMIN_KEY}).status_code
            == 200
        )
        assert client.get("/api/v1/system/audit-log").status_code == 403

    # Full 10-failure allowance still remains.
    statuses = [
        client.get("/api/v1/system/audit-log", headers={"X-Admin-Key": "wrong"}).status_code
        for _ in range(11)
    ]
    assert statuses[:10] == [403] * 10
    assert statuses[10] == 429


def test_valid_key_from_another_client_not_locked_out(session):
    attacker = TestClient(app, client=("203.0.113.20", 40000))
    admin = TestClient(app, client=("203.0.113.21", 40001))

    for _ in range(11):
        attacker.get("/api/v1/system/audit-log", headers={"X-Admin-Key": "wrong"})

    assert (
        attacker.get("/api/v1/system/audit-log", headers={"X-Admin-Key": "wrong"}).status_code
        == 429
    )
    assert (
        admin.get("/api/v1/system/audit-log", headers={"X-Admin-Key": ADMIN_KEY}).status_code == 200
    )


def test_trusted_proxy_xff_with_random_prefix_stays_in_one_bucket(session, monkeypatch):
    monkeypatch.setattr(settings, "TRUSTED_PROXY_IPS", "10.0.0.5")
    proxy_client = TestClient(app, client=("10.0.0.5", 40000))

    statuses = [
        proxy_client.get(
            "/api/v1/system/audit-log",
            headers={
                "X-Admin-Key": f"bad-{i}",
                "X-Forwarded-For": f"198.51.100.{i}, 203.0.113.55",
            },
        ).status_code
        for i in range(12)
    ]
    assert statuses[:10] == [403] * 10
    assert statuses[10:] == [429, 429]

    # Separate real client behind the same proxy still gets its own bucket.
    other = proxy_client.get(
        "/api/v1/system/audit-log",
        headers={
            "X-Admin-Key": ADMIN_KEY,
            "X-Forwarded-For": "198.51.100.99, 203.0.113.56",
        },
    )
    assert other.status_code == 200


def test_scoped_usage_read_key_is_not_throttled_as_failure(session):
    client = TestClient(app, client=("203.0.113.30", 40000))
    minted = client.post(
        "/api/v1/system/api-keys",
        json={"name": "reader"},
        headers={"X-Admin-Key": ADMIN_KEY},
    )
    assert minted.status_code == 201
    scoped_key = minted.json()["key"]

    for _ in range(15):
        r = client.get(
            "/api/v1/usage/sessions?provider_id=anthropic&account_id=default",
            headers={"X-Admin-Key": scoped_key},
        )
        assert r.status_code == 200

    # Even on admin-only routes, a valid scoped key returns 403 rather than 429.
    for _ in range(15):
        r = client.get("/api/v1/system/audit-log", headers={"X-Admin-Key": scoped_key})
        assert r.status_code == 403


SETTINGS = "/api/v1/system/settings"


def test_settings_probe_shares_the_failure_limit(session):
    client = TestClient(app, client=("203.0.113.40", 40000))
    for _ in range(10):
        client.get("/api/v1/system/audit-log", headers={"X-Admin-Key": "wrong"})

    # Locked out elsewhere: the probe must not confirm a correct guess.
    locked = client.get(SETTINGS, headers={"X-Admin-Key": ADMIN_KEY})
    assert locked.status_code == 429
    assert int(locked.headers["Retry-After"]) >= 1

    # The anonymous login bootstrap keeps working.
    anonymous = client.get(SETTINGS)
    assert anonymous.status_code == 200
    assert anonymous.json()["is_authenticated"] is False


def test_wrong_keys_on_the_settings_probe_count(session):
    client = TestClient(app, client=("203.0.113.41", 40000))
    for _ in range(10):
        r = client.get(SETTINGS, headers={"X-Admin-Key": "wrong"})
        assert r.status_code == 200
        assert r.json()["is_authenticated"] is False
    assert client.get(SETTINGS, headers={"X-Admin-Key": "wrong"}).status_code == 429
    r = client.get("/api/v1/system/audit-log", headers={"X-Admin-Key": ADMIN_KEY})
    assert r.status_code == 429


def test_session_cookie_still_works_while_locked_out(session, monkeypatch):
    monkeypatch.setattr("app.core.security.verify_session", lambda token: token == "valid")
    client = TestClient(app, client=("203.0.113.42", 40000))
    for _ in range(11):
        client.get("/api/v1/system/audit-log", headers={"X-Admin-Key": "wrong"})
    headers = {"X-Admin-Key": "wrong", "Cookie": "runway_session=valid"}
    assert client.get("/api/v1/system/audit-log", headers=headers).status_code == 200


@pytest.mark.parametrize(
    "path",
    ["/api/v1/system/audit-log", "/api/v1/usage/sessions?provider_id=anthropic&account_id=default"],
)
# "rwy_" sends the guess through the scoped-key lookup, which leaves the event loop.
@pytest.mark.parametrize("prefix", ["bad-", "rwy_"])
def test_parallel_guesses_do_not_exceed_the_limit(session, tmp_path, path, prefix):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'keys.db'}", connect_args={"check_same_thread": False}
    )
    SQLModel.metadata.create_all(engine)

    def own_session():
        with Session(engine) as s:
            yield s

    app.dependency_overrides[get_session] = own_session

    async def burst() -> list[int]:
        transport = httpx.ASGITransport(app=app, client=("203.0.113.43", 40000))
        async with httpx.AsyncClient(transport=transport, base_url="http://localhost") as client:
            responses = await asyncio.gather(
                *(client.get(path, headers={"X-Admin-Key": f"{prefix}{i}"}) for i in range(60))
            )
        return [r.status_code for r in responses]

    statuses = asyncio.run(burst())
    engine.dispose()
    assert statuses.count(403) == 10
    assert statuses.count(429) == 50
