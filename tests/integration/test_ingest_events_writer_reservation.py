"""A stale WAL read snapshot must not drop an ingest batch or local cards.

SQLite fails a deferred transaction that read, then tries to write after another
connection committed, at once with "database is locked" (busy_timeout is skipped).
Each read-then-write ingest path ends any open snapshot and reserves the writer
before its first read.
"""

import sqlite3
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import cast

import pytest
from fastapi import Request
from sqlalchemy import event, text
from sqlmodel import Session, SQLModel, select

from app.api.endpoints.fleet_ingest import _ingest_events, _write_local_cards_sync
from app.api.endpoints.fleet_pending_events import _promote_pending_event_rows
from app.core.db import create_sqlite_engine
from app.models.db import (
    ClaudeCloudSessionCheckpoint,
    LatestUsage,
    PendingUsageEvent,
    UsageEvent,
)
from app.models.schemas import LimitCard, UsageEventPush
from app.services import claude_cloud_collector
from app.services.event_ingestor import EventIngestor
from app.services.pricing_seed import seed_pricing_table


def _commit_concurrent_write(other: Session) -> None:
    other.execute(
        text("INSERT OR IGNORE INTO sidecar_source_revision (id, revision) VALUES (1, 1)")
    )
    other.execute(text("UPDATE sidecar_source_revision SET revision = revision"))
    other.commit()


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
        _commit_concurrent_write(other)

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


def test_write_local_cards_survives_a_commit_after_an_open_read_snapshot(tmp_path):
    engine = create_sqlite_engine(f"sqlite:///{tmp_path / 'local_cards.db'}")
    SQLModel.metadata.create_all(engine)

    with Session(engine) as session, Session(engine) as other:
        # An earlier ingest step left a read snapshot open...
        session.execute(text("SELECT count(*) FROM latest_usage")).all()
        # ...and the poller (another connection) committed a write since.
        _commit_concurrent_write(other)

        card = LimitCard(
            service_name="Anthropic",
            provider_id="anthropic",
            account_id="u@x",
            window_type="5h",
            used_value=10.0,
            limit_value=100.0,
            unit="percent",
            data_source="local",
            input_source="sidecar",
        )
        payload = SimpleNamespace(
            provider="anthropic",
            sidecar_id="win-01",
            completed_providers=None,
        )
        ctx = SimpleNamespace(session=session, payload=payload)

        _write_local_cards_sync(ctx, [card])

        assert session.exec(select(LatestUsage)).all()
    engine.dispose()


def test_promote_pending_event_rows_survives_a_commit_after_an_open_read_snapshot(tmp_path):
    engine = create_sqlite_engine(f"sqlite:///{tmp_path / 'pending.db'}")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as seed:
        seed_pricing_table(seed)
        push = UsageEventPush(
            provider_id="anthropic",
            account_id="default",
            account_source="default",
            event_id="msg_pending_snapshot",
            ts="2026-05-08T14:00:00+00:00",
            model_id="sonnet",
            tokens_input=10,
            tokens_output=5,
        )
        seed.add(
            PendingUsageEvent(
                provider_id="anthropic",
                sidecar_id="win-01",
                event_id=push.event_id,
                ts=datetime(2026, 5, 8, 14, 0, tzinfo=UTC),
                model_id=push.model_id,
                payload_json=push.model_dump_json(),
            )
        )
        seed.commit()

    with Session(engine) as session, Session(engine) as other:
        # Validation left a read snapshot open...
        pending = session.exec(select(PendingUsageEvent)).one()
        # ...and the poller (another connection) committed a write since.
        _commit_concurrent_write(other)

        _promote_pending_event_rows(
            cast(Request, None),
            session,
            [pending],
            "anthropic",
            "u@x",
            record_audit=False,
        )

        assert session.exec(select(PendingUsageEvent)).all() == []
        promoted = session.exec(select(UsageEvent)).one()
        assert promoted.event_id == "msg_pending_snapshot"
        assert promoted.account_id == "u@x"
    engine.dispose()


def test_promote_pending_event_rows_keeps_pending_on_partial_failure(tmp_path, monkeypatch):
    engine = create_sqlite_engine(f"sqlite:///{tmp_path / 'pending_retry.db'}")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as seed:
        seed_pricing_table(seed)
        push = UsageEventPush(
            provider_id="anthropic",
            account_id="default",
            account_source="default",
            event_id="msg_pending_fail",
            ts="2026-05-08T14:00:00+00:00",
            model_id="sonnet",
            tokens_input=10,
            tokens_output=5,
        )
        seed.add(
            PendingUsageEvent(
                provider_id="anthropic",
                sidecar_id="win-01",
                event_id=push.event_id,
                ts=datetime(2026, 5, 8, 14, 0, tzinfo=UTC),
                model_id=push.model_id,
                payload_json=push.model_dump_json(),
            )
        )
        seed.commit()

    def _boom(self, pushes, *, sidecar_id=None):
        raise RuntimeError("ingest exploded")

    monkeypatch.setattr(EventIngestor, "ingest", _boom)
    with Session(engine) as session:
        pending = session.exec(select(PendingUsageEvent)).one()
        with pytest.raises(RuntimeError, match="ingest exploded"):
            _promote_pending_event_rows(
                cast(Request, None),
                session,
                [pending],
                "anthropic",
                "u@x",
                record_audit=False,
            )
        session.rollback()
        remaining = session.exec(select(PendingUsageEvent)).all()
        assert [row.event_id for row in remaining] == ["msg_pending_fail"]
        assert session.exec(select(UsageEvent)).all() == []
    engine.dispose()


def test_claude_cloud_commit_reserves_writer_before_first_read(tmp_path, monkeypatch):
    db_path = tmp_path / "cloud_commit.db"
    engine = create_sqlite_engine(f"sqlite:///{db_path}")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as seed:
        seed_pricing_table(seed)
        seed.execute(
            text("INSERT OR IGNORE INTO sidecar_source_revision (id, revision) VALUES (1, 1)")
        )
        seed.commit()

    monkeypatch.setattr(claude_cloud_collector, "engine", engine)
    probe_result = {"other_committed": False}

    def _try_concurrent_write_on_first_select(
        _conn, _cursor, statement, _parameters, _context, _executemany
    ):
        if probe_result["done"] or not statement.lstrip().upper().startswith("SELECT"):
            return
        probe_result["done"] = True
        # With timeout=0 this succeeds only if `_commit` has NOT yet reserved
        # the writer before reading; if it succeeds, `_commit` fails on write
        # with "database is locked" (skipping busy_timeout).
        raw = sqlite3.connect(str(db_path), timeout=0)
        try:
            raw.execute("UPDATE sidecar_source_revision SET revision = revision WHERE id = 1")
            raw.commit()
            probe_result["other_committed"] = True
        except sqlite3.OperationalError:
            probe_result["other_committed"] = False
        finally:
            raw.close()

    probe_result["done"] = False
    event.listen(engine, "after_cursor_execute", _try_concurrent_write_on_first_select)
    try:
        push = UsageEventPush(
            provider_id="anthropic",
            account_id="u@x",
            event_id="msg_cloud_snapshot",
            ts="2026-05-08T14:00:00+00:00",
            model_id="sonnet",
            tokens_input=10,
            tokens_output=5,
        )
        inserted, _label = claude_cloud_collector._commit(
            account="u@x",
            digest="digest_1",
            events=[push],
            update={"last_event_at": "2026-05-08T14:00:00+00:00"},
            block=None,
        )
        assert inserted == 1
        assert probe_result["other_committed"] is False
    finally:
        event.remove(engine, "after_cursor_execute", _try_concurrent_write_on_first_select)

    with Session(engine) as check:
        assert check.exec(select(UsageEvent)).all()
        assert check.exec(select(ClaudeCloudSessionCheckpoint)).all()
    engine.dispose()
