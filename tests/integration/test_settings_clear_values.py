"""Set, clear and read back the settings whose clear value is ``""`` or ``0`` (#1673)."""

from __future__ import annotations

import pytest

from app.core.config import settings
from tests.fixtures.test_client import TestClient
from tests.integration._multi_account_provider_config_helpers import (
    _admin_headers,
    client_fixture,  # noqa: F401 — fixture
    session_fixture,  # noqa: F401 — fixture
)


@pytest.mark.parametrize(
    ("field", "value", "clear", "cleared"),
    [
        ("user_timezone", "Europe/Berlin", "", None),
        # A cleared browser preference reads back as the env default.
        ("browser_preference", "opera", "", settings.BROWSER_PREFERENCE),
        ("default_poll_interval_seconds", 120, 0, None),
    ],
)
def test_app_config_set_and_clear(client: TestClient, field, value, clear, cleared):
    def put(body: dict) -> None:
        r = client.put("/api/v1/system/app-config", json=body, headers=_admin_headers())
        assert r.status_code == 200, r.text

    def read():
        return client.get("/api/v1/system/app-config", headers=_admin_headers()).json()[field]

    put({field: value})
    assert read() == value
    put({field: None})
    assert read() == value
    put({field: clear})
    assert read() == cleared


def test_provider_poll_interval_set_and_clear(client: TestClient):
    def put(interval: int | None) -> None:
        r = client.put(
            "/api/v1/system/provider-config/opencode/default",
            json={"poll_interval_seconds": interval},
            headers=_admin_headers(),
        )
        assert r.status_code == 200, r.text

    def read() -> int | None:
        providers = client.get("/api/v1/system/provider-configs", headers=_admin_headers()).json()[
            "providers"
        ]
        opencode = next(p for p in providers if p["provider_id"] == "opencode")
        account = next(a for a in opencode["accounts"] if a["account_id"] == "default")
        return account["poll_interval_seconds"]

    put(600)
    assert read() == 600
    put(None)
    assert read() == 600
    put(0)
    assert read() is None
