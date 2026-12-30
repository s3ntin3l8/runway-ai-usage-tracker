"""Usage of a pass-through provider (Hermes) has no account to assign."""

from __future__ import annotations

from datetime import datetime

import pytest
from sqlmodel import Session, select

from app.models.db import CredentialTag, PendingUsageEvent, UsageEvent
from app.models.schemas import UsageEventPush
from tests.fixtures.test_client import TestClient
from tests.integration._fleet_credentials_helpers import (
    _add_provider_config,
    _isolated_ingest_key,  # noqa: F401 — fixture
    client_fixture,  # noqa: F401 — fixture
    session_fixture,  # noqa: F401 — fixture
)


def _add_pending(session: Session, provider_id: str) -> int:
    push = UsageEventPush(
        provider_id=provider_id,
        account_id="default",
        account_source="default",
        event_id=f"pass-through-{provider_id}",
        ts="2026-09-01T10:00:00Z",
        model_id="some-model",
    )
    row = PendingUsageEvent(
        provider_id=provider_id,
        event_id=push.event_id,
        sidecar_id="laptop",
        ts=datetime.fromisoformat(push.ts.replace("Z", "+00:00")),
        payload_json=push.model_dump_json(),
    )
    session.add(row)
    session.commit()
    assert row.id is not None
    return row.id


def _assign(client: TestClient, route: str, event_id: int, account_id: str):
    assignment = {"event_ids": [event_id], "account_id": account_id}
    body = assignment if route == "assign" else {"assignments": [assignment]}
    return client.post(f"/api/v1/fleet/events/pending/{route}", json=body)


@pytest.mark.parametrize("route", ["assign", "assign-batch"])
@pytest.mark.parametrize("provider_id", ["hermes", "hermes-custom"])
def test_pass_through_usage_cannot_be_assigned(
    client: TestClient, session: Session, route: str, provider_id: str
):
    # A stray config row under the same name must not make it assignable.
    _add_provider_config(session, provider_id=provider_id, account_id="alice@example.com")
    event_id = _add_pending(session, provider_id)

    response = _assign(client, route, event_id, "alice@example.com")

    assert response.status_code == 422, response.text
    assert "billing provider" in response.json()["detail"]
    assert [row.id for row in session.exec(select(PendingUsageEvent)).all()] == [event_id]
    assert session.exec(select(CredentialTag)).all() == []
    assert session.exec(select(UsageEvent)).all() == []


@pytest.mark.parametrize("route", ["assign", "assign-batch"])
def test_aliased_hermes_usage_is_still_assignable(client: TestClient, session: Session, route: str):
    _add_provider_config(session, provider_id="opencode", account_id="alice@example.com")
    event_id = _add_pending(session, "hermes-auto")

    response = _assign(client, route, event_id, "alice@example.com")

    assert response.status_code == 200, response.text
    assert session.exec(select(PendingUsageEvent)).all() == []
