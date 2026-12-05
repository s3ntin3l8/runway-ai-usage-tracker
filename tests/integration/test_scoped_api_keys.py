"""Scoped usage:read API keys (issue #997).

Every test runs on a network bind with ADMIN_API_KEY set and a non-loopback
client, and first asserts the keyless request is refused — otherwise the
loopback/no-key bypass in ``resolve_auth`` would let these pass vacuously.
"""

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.routing import APIRoute
from sqlmodel import Session, SQLModel, create_engine, select
from sqlmodel.pool import StaticPool

from app.core.db import get_session
from app.core.security import require_admin_key, require_usage_read
from app.main import app
from app.models.db import ApiKey, AuditLog
from app.services import api_keys
from tests.fixtures.test_client import TestClient

ADMIN = "admin-for-scoped-key-tests"


@pytest.fixture(name="session")
def session_fixture():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


@pytest.fixture(name="client")
def client_fixture(session, monkeypatch):
    for module in ("app.core.config", "app.core.security"):
        monkeypatch.setattr(f"{module}.settings.APP_HOST", "0.0.0.0")
        monkeypatch.setattr(f"{module}.settings.ADMIN_API_KEY", ADMIN)
    app.dependency_overrides[get_session] = lambda: session
    yield TestClient(app, client=("203.0.113.7", 40000))
    app.dependency_overrides.clear()


def _admin() -> dict[str, str]:
    return {"X-Admin-Key": ADMIN}


def _mint(client: TestClient, name: str = "mullion") -> dict[str, Any]:
    response = client.post("/api/v1/system/api-keys", json={"name": name}, headers=_admin())
    assert response.status_code == 201, response.text
    return response.json()


def test_read_key_fetches_limits(client):
    assert client.get("/api/v1/usage/limits").status_code == 403
    key = _mint(client)["key"]
    response = client.get("/api/v1/usage/limits", headers={"X-Admin-Key": key})
    assert response.status_code == 200
    assert "limits" in response.json()


@pytest.mark.parametrize("path", ["/api/v1/usage/limits", "/api/v1/usage/forecast"])
def test_read_key_never_triggers_the_empty_table_collection(client, monkeypatch, path):
    from unittest.mock import AsyncMock

    collect = AsyncMock(return_value=[])
    monkeypatch.setattr("app.services.collector_manager.manager.collect_all", collect)
    key = _mint(client)["key"]
    response = client.get(path, headers={"X-Admin-Key": key})
    assert response.status_code == 200
    collect.assert_not_called()
    # The admin path keeps its bootstrap fallback — not shadowed by a cached
    # empty answer from the scoped request.
    response = client.get(path, headers=_admin())
    assert response.status_code == 200
    collect.assert_awaited_once()


def test_every_usage_collection_fallback_is_gated():
    """A new `manager.collect_all()` in a usage endpoint must check
    `may_trigger_collection`, or a read key could start a collection."""
    from pathlib import Path

    endpoints = Path(__file__).resolve().parents[2] / "app" / "api" / "endpoints"
    for source in sorted(endpoints.glob("usage_*.py")):
        text = source.read_text(encoding="utf-8")
        calls = text.count("manager.collect_all(")
        guards = text.count("may_trigger_collection(request)")
        assert guards >= calls, f"{source.name}: {calls} collect_all call(s), {guards} guard(s)"


def test_read_key_is_refused_on_usage_mutations(client):
    key = _mint(client)["key"]
    headers = {"X-Admin-Key": key}
    assert client.post("/api/v1/usage/reset/anthropic", headers=headers).status_code == 403
    assert client.post("/api/v1/usage/collect/anthropic", headers=headers).status_code == 403


def test_read_key_cannot_mint_a_session_or_manage_keys(client):
    key = _mint(client)["key"]
    headers = {"X-Admin-Key": key}
    assert client.post("/api/v1/auth/session", json={"key": key}).status_code in (401, 403)
    assert client.post("/api/v1/auth/session", json={"key": key}, headers=headers).status_code in (
        401,
        403,
    )
    assert client.get("/api/v1/system/api-keys", headers=headers).status_code == 403
    assert (
        client.post("/api/v1/system/api-keys", json={"name": "x"}, headers=headers).status_code
        == 403
    )


def _api_routes() -> list[Any]:
    """Every API route with its full path and dependant.

    Newer FastAPI wraps an included router in a lazy object rather than
    flattening it into ``app.routes``; its effective contexts carry the
    resolved path and dependency tree.
    """
    found: list[Any] = []
    for route in app.routes:
        if isinstance(route, APIRoute):
            found.append(route)
        contexts = getattr(route, "effective_route_contexts", None)
        if contexts is not None:
            found.extend(contexts() if callable(contexts) else contexts)
    return found


def _depends_on(route: Any, target: Any) -> bool:
    stack = [route.dependant]
    while stack:
        dep = stack.pop()
        if dep.call is target:
            return True
        stack.extend(dep.dependencies)
    return False


def _concrete(path: str) -> str:
    import re

    return re.sub(r"\{[^}]+\}", "1", path)


def test_read_key_gets_403_on_every_admin_route_and_usage_write(client):
    """Walk the app: the key works only on GET/HEAD of usage-read routes."""
    key = _mint(client)["key"]
    checked = 0
    for route in _api_routes():
        admin = _depends_on(route, require_admin_key)
        usage = _depends_on(route, require_usage_read)
        if not (admin or usage):
            continue
        for method in route.methods - {"HEAD"}:
            if usage and not admin and method == "GET":
                continue  # the one surface the key is for
            path = _concrete(route.path)
            response = client.request(method, path, headers={"X-Admin-Key": key}, json={})
            assert response.status_code == 403, f"{method} {route.path}: {response.status_code}"
            checked += 1
    assert checked > 50  # the walk must actually reach the admin surface


def test_revocation_is_immediate(client, session):
    created = _mint(client)
    headers = {"X-Admin-Key": created["key"]}
    assert client.get("/api/v1/usage/limits", headers=headers).status_code == 200
    response = client.delete(f"/api/v1/system/api-keys/{created['id']}", headers=_admin())
    assert response.status_code == 200
    assert response.json()["revoked_at"] is not None
    assert client.get("/api/v1/usage/limits", headers=headers).status_code == 403


def test_unknown_and_malformed_keys_are_refused(client):
    _mint(client)
    for value in ("rwy_not-a-real-key", "garbage", ""):
        assert client.get("/api/v1/usage/limits", headers={"X-Admin-Key": value}).status_code == 403


def test_list_never_returns_the_secret_and_stores_only_a_hash(client, session):
    created = _mint(client, "poller")
    secret = created["key"]
    assert secret.startswith(api_keys.KEY_PREFIX)
    listed = client.get("/api/v1/system/api-keys", headers=_admin()).json()["api_keys"]
    assert len(listed) == 1
    assert "key" not in listed[0]
    assert listed[0]["name"] == "poller"
    assert secret.startswith(listed[0]["prefix"])
    row = session.exec(select(ApiKey)).one()
    assert row.key_hash == api_keys.hash_key(secret)
    assert secret not in row.key_hash


def test_create_and_revoke_are_audited_by_name_without_the_secret(client, session):
    created = _mint(client, "mullion")
    client.delete(f"/api/v1/system/api-keys/{created['id']}", headers=_admin())
    client.delete(f"/api/v1/system/api-keys/{created['id']}", headers=_admin())  # idempotent
    rows = session.exec(select(AuditLog).order_by(AuditLog.id)).all()
    assert [r.action for r in rows] == ["api_key.create", "api_key.revoke"]
    for r in rows:
        assert "mullion" in (r.payload_json or "")
        assert created["key"] not in (r.payload_json or "")


async def test_scoped_request_is_attributed_to_the_key_name(client, session):
    from starlette.requests import Request

    key = _mint(client, "mullion")["key"]
    request = Request(
        {"type": "http", "method": "GET", "path": "/", "headers": [], "client": ("203.0.113.7", 1)}
    )
    await require_usage_read(request, x_admin_key=key, session_cookie=None, session=session)
    assert request.state.auth.actor_type == "scoped-key"
    assert request.state.auth.actor == "api-key:mullion"
    assert request.state.admin_actor == "api-key:mullion"


def test_last_used_is_recorded_and_throttled(client, session):
    created = _mint(client)
    headers = {"X-Admin-Key": created["key"]}
    client.get("/api/v1/usage/limits", headers=headers)
    row = session.get(ApiKey, created["id"])
    assert row is not None and row.last_used_at is not None
    first = row.last_used_at
    client.get("/api/v1/usage/limits", headers=headers)
    session.refresh(row)
    assert row.last_used_at == first  # within the resolution window: no write
    row.last_used_at = datetime.now(UTC) - timedelta(minutes=5)
    session.add(row)
    session.commit()
    client.get("/api/v1/usage/limits", headers=headers)
    session.refresh(row)
    assert row.last_used_at > datetime.now(UTC) - timedelta(minutes=1)


def test_admin_key_still_works_on_usage_and_blank_name_is_rejected(client):
    assert client.get("/api/v1/usage/limits", headers=_admin()).status_code == 200
    response = client.post("/api/v1/system/api-keys", json={"name": "   "}, headers=_admin())
    assert response.status_code == 422


def test_active_key_names_are_unique_but_a_revoked_name_is_reusable(client):
    created = _mint(client, "mullion")
    response = client.post("/api/v1/system/api-keys", json={"name": "mullion"}, headers=_admin())
    assert response.status_code == 409
    client.delete(f"/api/v1/system/api-keys/{created['id']}", headers=_admin())
    _mint(client, "mullion")


def test_revoke_unknown_key_is_404(client):
    response = client.delete("/api/v1/system/api-keys/999", headers=_admin())
    assert response.status_code == 404


def test_create_rejects_unknown_scope(session):
    with pytest.raises(ValueError):
        api_keys.create(session, name="x", scope="admin")
