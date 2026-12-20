"""A stale WAL read snapshot must not drop an ingest batch.

SQLite fails a deferred transaction that read, then tries to write after another
connection committed, at once with "database is locked" (busy_timeout is skipped).
`_ingest_events` ends the snapshot and reserves the writer first.
"""

from types import SimpleNamespace

from sqlalchemy import text
from sqlmodel import Session, SQLModel, select

from app.api.endpoints.fleet_ingest import _ingest_events
from app.core.db import create_sqlite_engine
from app.models.db import UsageEvent
from app.models.schemas import UsageEventPush
from app.services.pricing_seed import seed_pricing_table


def test_ingest_survives_a_commit_after_an_open_read_snapshot(tmp_path):
    engine = create_sqlite_engine(f"sqlite:///{tmp_path / 'ingest.db'}")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as seed:
        seed_pricing_table(seed)
        seed.commit()

    with Session(engine) as session, Session(engine) as other:
        # An earlier ingest step left a read snapshot open...
        session.execute(text("SELECT count(*) FROM usage_events")).all()
        # ...and the poller (another connection) committed a write since.
        other.execute(text("UPDATE sidecar_source_revision SET revision = revision"))
        other.execute(
            text("INSERT OR IGNORE INTO sidecar_source_revision (id, revision) VALUES (1, 1)")
        )
        other.commit()

        payload = SimpleNamespace(
            events=[
                UsageEventPush(
                    provider_id="anthropic",
                    account_id="u@x",
                    event_id="msg_snapshot",
                    ts="2026-05-08T14:00:00+00:00",
                    model_id="sonnet",
                    tokens_input=10,
                    tokens_output=5,
                )
            ],
            sidecar_id="win-01",
            session_names=None,
            claude_remote_sessions=None,
        )
        ctx = SimpleNamespace(session=session, payload=payload)

        _result, events_error, _names, _names_error = _ingest_events(ctx)

        assert events_error is False
        assert session.exec(select(UsageEvent)).all()
    engine.dispose()
