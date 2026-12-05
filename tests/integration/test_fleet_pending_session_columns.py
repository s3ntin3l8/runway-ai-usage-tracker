"""The pending-events review groups on stored columns, not on payload JSON (#911)."""

from __future__ import annotations

import re

from sqlmodel import Session, select

from tests.fixtures.test_client import TestClient
from tests.integration._fleet_credentials_helpers import (
    _isolated_ingest_key,  # noqa: F401 — fixture
    client_fixture,  # noqa: F401 — fixture
    session_fixture,  # noqa: F401 — fixture
)


def _push(event_id: str, session_id: str | None, model_id: str, ts: str):
    from app.models.schemas import UsageEventPush

    return UsageEventPush(
        provider_id="xai",
        account_id="default",
        account_source="default",
        event_id=event_id,
        ts=ts,
        model_id=model_id,
        session_id=session_id,
    )


def test_ingested_pending_events_group_by_session_and_search_by_model(
    client: TestClient, session: Session
):
    from app.models.db import PendingUsageEvent
    from app.services.event_ingestor import EventIngestor

    EventIngestor(session).ingest(
        [
            _push("shared-1", "session-a", "grok-4", "2026-09-01T10:00:00Z"),
            _push("shared-2", "session-a", "grok-4", "2026-09-01T10:01:00Z"),
            _push("lonely-1", None, "grok-code", "2026-09-01T10:02:00Z"),
            _push("lonely-2", "", "grok-code", "2026-09-01T10:03:00Z"),
        ],
        sidecar_id="laptop",
    )
    session.commit()

    stored = {
        row.event_id: (row.session_id, row.model_id)
        for row in session.exec(select(PendingUsageEvent)).all()
    }
    assert stored == {
        "shared-1": ("session-a", "grok-4"),
        "shared-2": ("session-a", "grok-4"),
        "lonely-1": (None, "grok-code"),
        # An empty session id is no session id: stored as NULL.
        "lonely-2": (None, "grok-code"),
    }

    response = client.get("/api/v1/fleet/events/pending/sessions")
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["total_events"] == 4
    assert data["total_groups"] == 3
    shared = next(item for item in data["items"] if item["session_id"] == "session-a")
    assert shared["event_count"] == 2
    assert shared["model_ids"] == ["grok-4"]
    # Rows without a session id never merge, not even with each other.
    standalone = [item for item in data["items"] if item["session_id"] is None]
    assert [item["event_count"] for item in standalone] == [1, 1]

    by_model = client.get("/api/v1/fleet/events/pending/sessions", params={"search": "CODE"})
    assert by_model.status_code == 200, by_model.text
    assert by_model.json()["total_groups"] == 2
    assert by_model.json()["matching_events"] == 2
    assert {item["session_id"] for item in by_model.json()["items"]} == {None}


def test_reingesting_a_pending_event_updates_its_columns(client: TestClient, session: Session):
    from app.models.db import PendingUsageEvent
    from app.services.event_ingestor import EventIngestor

    EventIngestor(session).ingest(
        [_push("moving", None, "grok-4", "2026-09-01T10:00:00Z")], sidecar_id="laptop"
    )
    session.commit()
    EventIngestor(session).ingest(
        [_push("moving", "session-b", "grok-3", "2026-09-01T10:00:00Z")], sidecar_id="laptop"
    )
    session.commit()

    row = session.exec(select(PendingUsageEvent)).one()
    assert (row.session_id, row.model_id) == ("session-b", "grok-3")


def test_pending_session_query_reads_no_payload_json():
    from app.api.endpoints.fleet_pending_events import _PENDING_SESSION_GROUPS_SQL

    sql = str(_PENDING_SESSION_GROUPS_SQL)
    assert not re.search(r"\bjson_(extract|type|valid)\s*\(", sql)
    assert "payload_json" not in sql
