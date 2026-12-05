"""init_db fills pending_usage_events.session_id / model_id from older payloads.

The Fleet review groups pending events on those columns instead of parsing
every payload (#911), so rows parked before the columns existed are
backfilled once, with the same "non-empty text, else NULL" rule the old
``json_extract`` query applied.
"""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlmodel import SQLModel, create_engine

from app.core import db

ROWS = [
    # event_id, payload_json, expected (session_id, model_id)
    ("both", '{"session_id": "sess-1", "model_id": "grok-4"}', ("sess-1", "grok-4")),
    ("no-session", '{"model_id": "grok-4"}', (None, "grok-4")),
    ("empty-ids", '{"session_id": "", "model_id": ""}', (None, None)),
    ("numeric-session", '{"session_id": 4711, "model_id": "grok-3"}', (None, "grok-3")),
    ("null-session", '{"session_id": null, "model_id": null}', (None, None)),
    ("array", '["session_id", "model_id"]', (None, None)),
    ("invalid", "not json at all", (None, None)),
]


def _read(engine) -> dict[str, tuple[str | None, str | None]]:
    with engine.connect() as conn:
        return {
            row[0]: (row[1], row[2])
            for row in conn.execute(
                text("SELECT event_id, session_id, model_id FROM pending_usage_events")
            )
        }


@pytest.mark.parametrize("legacy", [True, False], ids=["columns-missing", "columns-null"])
def test_init_db_backfills_pending_event_ids_once(monkeypatch, legacy):
    engine = create_engine("sqlite://")
    monkeypatch.setattr(db, "engine", engine)
    SQLModel.metadata.create_all(engine)
    with engine.begin() as conn:
        if legacy:
            # A database from before the columns: init_db must add them.
            conn.execute(text("DROP INDEX ix_pending_usage_events_provider_sidecar_session"))
            conn.execute(text("ALTER TABLE pending_usage_events DROP COLUMN session_id"))
            conn.execute(text("ALTER TABLE pending_usage_events DROP COLUMN model_id"))
        # Raw SQL, so the model's write hook does not fill the columns.
        for event_id, payload, _ in ROWS:
            conn.execute(
                text(
                    "INSERT INTO pending_usage_events "
                    "(provider_id, event_id, sidecar_id, ts, reason, payload_json, "
                    " first_seen, last_seen) "
                    "VALUES ('xai', :event_id, 'host-a', '2026-09-01 10:00:00', "
                    "'account_unresolved', :payload, '2026-09-01 10:00:00', "
                    "'2026-09-01 10:00:00')"
                ),
                {"event_id": event_id, "payload": payload},
            )

    db.init_db()

    expected = {event_id: ids for event_id, _, ids in ROWS}
    assert _read(engine) == expected
    with engine.connect() as conn:
        indexes = {row[1] for row in conn.execute(text("PRAGMA index_list(pending_usage_events)"))}
    assert "ix_pending_usage_events_provider_sidecar_session" in indexes

    # A second start writes nothing and leaves every value as it was.
    with engine.connect() as conn:
        assert db._backfill_pending_event_ids(conn) == 0
    db.init_db()
    assert _read(engine) == expected


def test_backfill_leaves_ids_the_ingestor_already_wrote():
    engine = create_engine("sqlite://")
    SQLModel.metadata.create_all(engine)
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO pending_usage_events "
                "(provider_id, event_id, sidecar_id, ts, reason, payload_json, "
                " first_seen, last_seen, session_id, model_id) "
                "VALUES ('xai', 'e1', 'host-a', '2026-09-01 10:00:00', "
                '\'account_unresolved\', \'{"session_id": "s", "model_id": "m"}\', '
                "'2026-09-01 10:00:00', '2026-09-01 10:00:00', 's', 'm')"
            )
        )
    with engine.connect() as conn:
        assert db._backfill_pending_event_ids(conn) == 0
    assert _read(engine) == {"e1": ("s", "m")}
