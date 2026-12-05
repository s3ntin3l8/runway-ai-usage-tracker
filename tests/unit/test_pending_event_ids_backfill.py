"""init_db fills pending_usage_events.session_id / model_id from older payloads.

The Fleet review groups pending events on those columns instead of parsing
every payload (#911), so rows parked before the columns existed are
backfilled once, with the same "non-empty text, else NULL" rule the old
``json_extract`` query applied.
"""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from sqlmodel import SQLModel, create_engine

from app.core import db
from app.models.db_usage import pending_payload_ids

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


# The ORM write hook (pending_payload_ids) and the init_db backfill (SQL) are
# two copies of one rule; rows ingested now and rows backfilled later must
# land on the same group key, so both are run over the same payloads.
PARITY_PAYLOADS = [
    '{"session_id": "sess-1", "model_id": "grok-4"}',
    '{"session_id": "", "model_id": ""}',
    '{"session_id": " ", "model_id": "  m  "}',
    '{"session_id": null, "model_id": null}',
    '{"session_id": 4711, "model_id": 1.5}',
    '{"session_id": true, "model_id": false}',
    '{"session_id": ["a"], "model_id": {"b": 1}}',
    '{"session_id": "s\u00e9ssion-\u2603", "model_id": "mod\u00e8le"}',
    '{"model_id": "only-model"}',
    '{"session_id": "only-session"}',
    "{}",
    '["session_id", "model_id"]',
    '"sess-1"',
    "42",
    "null",
    "not json at all",
    "",
]


@pytest.mark.parametrize("payload", PARITY_PAYLOADS)
def test_backfill_matches_the_orm_write_rule(payload):
    engine = create_engine("sqlite://")
    SQLModel.metadata.create_all(engine)
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO pending_usage_events "
                "(provider_id, event_id, sidecar_id, ts, reason, payload_json, "
                " first_seen, last_seen) "
                "VALUES ('xai', 'e1', 'host-a', '2026-09-01 10:00:00', "
                "'account_unresolved', :payload, '2026-09-01 10:00:00', "
                "'2026-09-01 10:00:00')"
            ),
            {"payload": payload},
        )
    with engine.connect() as conn:
        db._backfill_pending_event_ids(conn)
    assert _read(engine) == {"e1": pending_payload_ids(payload)}


def _seed_one(engine) -> None:
    SQLModel.metadata.create_all(engine)
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO pending_usage_events "
                "(provider_id, event_id, sidecar_id, ts, reason, payload_json, "
                " first_seen, last_seen) "
                "VALUES ('xai', 'e1', 'host-a', '2026-09-01 10:00:00', "
                "'account_unresolved', '{\"session_id\": \"s\"}', "
                "'2026-09-01 10:00:00', '2026-09-01 10:00:00')"
            )
        )


def test_init_db_survives_a_sqlite_without_json_functions(monkeypatch, caplog):
    """A build the capability check only warns about must still start."""
    engine = create_engine("sqlite://")
    monkeypatch.setattr(db, "engine", engine)
    monkeypatch.setattr(
        db, "_sqlite_json_functions_problem", lambda: "this SQLite build has no JSON functions"
    )
    _seed_one(engine)

    with caplog.at_level("WARNING", logger=db.logger.name):
        db.init_db()

    assert _read(engine) == {"e1": (None, None)}
    assert "Skipped the pending_usage_events id backfill" in caplog.text
    assert "no JSON functions" in caplog.text


def test_backfill_failure_on_a_capable_sqlite_is_not_reported_as_a_capability_gap(
    monkeypatch, caplog
):
    """A lock or I/O error must raise, not log 'this SQLite build cannot run it'."""
    engine = create_engine("sqlite://")
    _seed_one(engine)
    monkeypatch.setattr(db, "_sqlite_json_functions_problem", lambda: None)
    monkeypatch.setattr(
        db,
        "_PENDING_EVENT_ID_BACKFILLS",
        ("UPDATE pending_usage_events SET session_id = no_such_function(payload_json)",),
    )

    with engine.connect() as conn, pytest.raises(OperationalError):
        db._backfill_pending_event_ids(conn)
    assert "Skipped the pending_usage_events id backfill" not in caplog.text
