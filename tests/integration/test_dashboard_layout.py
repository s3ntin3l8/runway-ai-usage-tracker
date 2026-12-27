import json
import os
import tempfile

import pytest
from sqlmodel import Session, SQLModel, create_engine

from app.core.db import get_session
from app.main import app
from app.models.db import SystemConfig
from tests.fixtures.test_client import TestClient


@pytest.fixture(name="session")
def session_fixture():
    fd, db_path = tempfile.mkstemp()
    os.close(fd)
    db_url = f"sqlite:///{db_path}"
    engine = create_engine(db_url, connect_args={"check_same_thread": False})
    try:
        SQLModel.metadata.create_all(engine)
        with Session(engine) as session:
            yield session
    finally:
        engine.dispose()
        os.remove(db_path)


@pytest.fixture(name="client")
def client_fixture(session: Session):
    def get_session_override():
        return session

    app.dependency_overrides[get_session] = get_session_override
    client = TestClient(app)
    yield client
    app.dependency_overrides.clear()


def test_get_dashboard_layout_empty_default(client: TestClient):
    r = client.get("/api/v1/system/dashboard-layout")
    assert r.status_code == 200
    assert r.json() == {"provider_order": [], "account_order": [], "card_orders": {}}


def test_put_and_get_roundtrip(client: TestClient, monkeypatch):
    for module in ("app.core.config", "app.core.security"):
        monkeypatch.setattr(f"{module}.settings.APP_HOST", "0.0.0.0")
        monkeypatch.setattr(f"{module}.settings.ADMIN_API_KEY", "layout-admin")
    client.headers["X-Admin-Key"] = "layout-admin"
    body = {
        "provider_order": ["anthropic", "gemini"],
        "account_order": ["gemini:default", "anthropic:acc1"],
        "card_orders": {"anthropic": ["acc1|Claude Pro||5hr_limit"]},
    }
    r = client.put("/api/v1/system/dashboard-layout", json=body)
    assert r.status_code == 200
    assert r.json() == {"status": "saved"}

    r2 = client.get("/api/v1/system/dashboard-layout")
    assert r2.status_code == 200
    assert r2.json() == body


def test_put_malformed_rejected(client: TestClient):
    # provider_order must be a list of strings
    r = client.put(
        "/api/v1/system/dashboard-layout",
        json={"provider_order": [1, 2], "card_orders": {}},
    )
    assert r.status_code == 422


def test_put_overwrites_previous(client: TestClient):
    client.put(
        "/api/v1/system/dashboard-layout",
        json={"provider_order": ["a"], "card_orders": {}},
    )
    client.put(
        "/api/v1/system/dashboard-layout",
        json={"provider_order": ["b"], "card_orders": {}},
    )
    r = client.get("/api/v1/system/dashboard-layout")
    assert r.json()["provider_order"] == ["b"]


def _put(client: TestClient, body: dict) -> dict:
    assert client.put("/api/v1/system/dashboard-layout", json=body).status_code == 200
    return client.get("/api/v1/system/dashboard-layout").json()


@pytest.mark.parametrize("settings_first", [True, False])
def test_each_page_keeps_the_other_order(client: TestClient, settings_first: bool):
    saves = [{"provider_order": ["b", "a"]}, {"account_order": ["a:x", "b:default"]}]
    if not settings_first:
        saves.reverse()
    _put(client, saves[0])
    layout = _put(client, saves[1])
    assert layout["provider_order"] == ["b", "a"]
    assert layout["account_order"] == ["a:x", "b:default"]


@pytest.mark.parametrize(
    ("stored", "providers", "accounts"),
    [
        (["b:default", "a:x"], [], ["b:default", "a:x"]),
        (["b", "a"], ["b", "a"], []),
    ],
)
def test_old_shared_field_is_sorted_by_form(
    client: TestClient, session: Session, stored: list, providers: list, accounts: list
):
    session.add(
        SystemConfig(
            dashboard_layout_json=json.dumps({"provider_order": stored, "card_orders": {}})
        )
    )
    session.commit()
    layout = client.get("/api/v1/system/dashboard-layout").json()
    assert layout["provider_order"] == providers
    assert layout["account_order"] == accounts


def test_account_keys_from_an_old_client_keep_the_provider_order(client: TestClient):
    _put(client, {"provider_order": ["b", "a"]})
    layout = _put(client, {"provider_order": ["a:x"], "card_orders": {}})
    assert layout["provider_order"] == ["b", "a"]
    assert layout["account_order"] == ["a:x"]
