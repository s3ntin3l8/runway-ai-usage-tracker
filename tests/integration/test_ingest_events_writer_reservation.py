"""A stale WAL read snapshot must not drop an ingest batch or local cards.

SQLite fails a deferred transaction that read, then tries to write after another
connection committed, at once with "database is locked" (busy_timeout is skipped).
Each read-then-write ingest path ends any open snapshot and reserves the writer
before its first read.
"""

import asyncio
import sqlite3
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import cast

import pytest
from fastapi import Request
from sqlalchemy import event, text
from sqlmodel import Session, SQLModel, select

from app.api.endpoints import fleet_pending_events
from app.api.endpoints.fleet_ingest import _ingest_events, _write_local_cards_sync
from app.api.endpoints.fleet_pending_events import (
    PendingEventAssignment,
    PendingEventBatchAssignment,
    _promote_pending_event_rows,
    assign_pending_usage_events_batch,
)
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
            sidecar_version=None,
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


def test_promote_pending_event_rows_re_reserves_across_batches_and_delete(tmp_path):
    db_path = tmp_path / "pending_multi.db"
    engine = create_sqlite_engine(f"sqlite:///{db_path}")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as seed:
        seed_pricing_table(seed)
        seed.execute(
            text("INSERT OR IGNORE INTO sidecar_source_revision (id, revision) VALUES (1, 1)")
        )
        for sidecar_id, event_id in (("win-01", "msg_pending_a"), ("mac-01", "msg_pending_b")):
            push = UsageEventPush(
                provider_id="anthropic",
                account_id="default",
                account_source="default",
                event_id=event_id,
                ts="2026-05-08T14:00:00+00:00",
                model_id="sonnet",
                tokens_input=10,
                tokens_output=5,
            )
            seed.add(
                PendingUsageEvent(
                    provider_id="anthropic",
                    sidecar_id=sidecar_id,
                    event_id=push.event_id,
                    ts=datetime(2026, 5, 8, 14, 0, tzinfo=UTC),
                    model_id=push.model_id,
                    payload_json=push.model_dump_json(),
                )
            )
        seed.commit()

    def _writer_is_held() -> bool:
        raw = sqlite3.connect(str(db_path), timeout=0)
        try:
            raw.execute("UPDATE sidecar_source_revision SET revision = revision WHERE id = 1")
            raw.commit()
            return False
        except sqlite3.OperationalError:
            return True
        finally:
            raw.close()

    with Session(engine) as session:
        rows = list(session.exec(select(PendingUsageEvent)).all())
        probes: list[tuple[str, bool]] = []
        state = {"awaiting_next_select": True}

        def _on_commit(_session):
            state["awaiting_next_select"] = True

        def _probe_after_execute(_conn, _cursor, statement, _parameters, _context, _executemany):
            upper = statement.lstrip().upper()
            if not upper.startswith("SELECT"):
                return
            if "PENDING_USAGE_EVENTS" in upper:
                probes.append(("pending_refresh", _writer_is_held()))
                return
            if state["awaiting_next_select"]:
                probes.append(("post_commit_select", _writer_is_held()))
                state["awaiting_next_select"] = False

        event.listen(session, "after_commit", _on_commit)
        event.listen(engine, "after_cursor_execute", _probe_after_execute)
        try:
            _promote_pending_event_rows(
                cast(Request, None),
                session,
                rows,
                "anthropic",
                "u@x",
                record_audit=False,
            )
        finally:
            event.remove(engine, "after_cursor_execute", _probe_after_execute)
            event.remove(session, "after_commit", _on_commit)

        assert probes, "expected probes on post-commit SELECTs"
        assert any(kind == "pending_refresh" for kind, _ in probes)
        assert len([kind for kind, _ in probes if kind == "post_commit_select"]) >= 2
        assert all(held for _, held in probes), f"unreserved SELECT detected: {probes}"
        assert session.exec(select(PendingUsageEvent)).all() == []
        promoted = {row.event_id for row in session.exec(select(UsageEvent)).all()}
        assert promoted == {"msg_pending_a", "msg_pending_b"}
    engine.dispose()


def test_promote_pending_event_rows_keeps_pending_on_partial_failure(tmp_path, monkeypatch):
    engine = create_sqlite_engine(f"sqlite:///{tmp_path / 'pending_retry.db'}")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as seed:
        seed_pricing_table(seed)
        for sidecar_id, event_id in (
            ("win-01", "msg_pending_ok"),
            ("mac-01", "msg_pending_fail"),
        ):
            push = UsageEventPush(
                provider_id="anthropic",
                account_id="default",
                account_source="default",
                event_id=event_id,
                ts="2026-05-08T14:00:00+00:00",
                model_id="sonnet",
                tokens_input=10,
                tokens_output=5,
            )
            seed.add(
                PendingUsageEvent(
                    provider_id="anthropic",
                    sidecar_id=sidecar_id,
                    event_id=push.event_id,
                    ts=datetime(2026, 5, 8, 14, 0, tzinfo=UTC),
                    model_id=push.model_id,
                    payload_json=push.model_dump_json(),
                )
            )
        seed.commit()

    real_ingest = EventIngestor.ingest
    calls = {"count": 0}

    def _fail_second(self, pushes, *, sidecar_id=None):
        calls["count"] += 1
        if calls["count"] == 2:
            raise RuntimeError("ingest exploded")
        return real_ingest(self, pushes, sidecar_id=sidecar_id)

    monkeypatch.setattr(EventIngestor, "ingest", _fail_second)
    with Session(engine) as session:
        rows = list(session.exec(select(PendingUsageEvent)).all())
        with pytest.raises(RuntimeError, match="ingest exploded"):
            _promote_pending_event_rows(
                cast(Request, None),
                session,
                rows,
                "anthropic",
                "u@x",
                record_audit=False,
            )
        session.rollback()
        remaining = session.exec(select(PendingUsageEvent)).all()
        assert {row.event_id for row in remaining} == {"msg_pending_ok", "msg_pending_fail"}
        assert {row.event_id for row in session.exec(select(UsageEvent)).all()} == {
            "msg_pending_ok"
        }

        monkeypatch.setattr(EventIngestor, "ingest", real_ingest)
        _promote_pending_event_rows(
            cast(Request, None),
            session,
            remaining,
            "anthropic",
            "u@x",
            record_audit=False,
        )
        assert session.exec(select(PendingUsageEvent)).all() == []
        promoted = [row.event_id for row in session.exec(select(UsageEvent)).all()]
        assert sorted(promoted) == ["msg_pending_fail", "msg_pending_ok"]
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
    probe_result = {"ingest_other_committed": None, "checkpoint_other_committed": None}

    def _writer_committed() -> bool:
        # With timeout=0 this succeeds only if `_commit` has NOT reserved the
        # writer before reading; if it succeeds, `_commit` fails on write with
        # "database is locked" (skipping busy_timeout).
        raw = sqlite3.connect(str(db_path), timeout=0)
        try:
            raw.execute("UPDATE sidecar_source_revision SET revision = revision WHERE id = 1")
            raw.commit()
            return True
        except sqlite3.OperationalError:
            return False
        finally:
            raw.close()

    def _try_concurrent_write_on_select(
        _conn, _cursor, statement, _parameters, _context, _executemany
    ):
        upper = statement.lstrip().upper()
        if not upper.startswith("SELECT"):
            return
        if probe_result["ingest_other_committed"] is None:
            probe_result["ingest_other_committed"] = _writer_committed()
        if (
            probe_result["checkpoint_other_committed"] is None
            and "CLAUDE_CLOUD_SESSION_CHECKPOINT" in upper
        ):
            probe_result["checkpoint_other_committed"] = _writer_committed()

    event.listen(engine, "after_cursor_execute", _try_concurrent_write_on_select)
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
        assert probe_result["ingest_other_committed"] is False
        assert probe_result["checkpoint_other_committed"] is False
    finally:
        event.remove(engine, "after_cursor_execute", _try_concurrent_write_on_select)

    with Session(engine) as check:
        assert check.exec(select(UsageEvent)).all()
        assert check.exec(select(ClaudeCloudSessionCheckpoint)).all()
    engine.dispose()


def test_assign_pending_usage_events_batch_reserves_writer_before_delete(tmp_path, monkeypatch):
    db_path = tmp_path / "pending_batch.db"
    engine = create_sqlite_engine(f"sqlite:///{db_path}")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as seed:
        seed_pricing_table(seed)
        seed.execute(
            text("INSERT OR IGNORE INTO sidecar_source_revision (id, revision) VALUES (1, 1)")
        )
        push = UsageEventPush(
            provider_id="anthropic",
            account_id="default",
            account_source="default",
            event_id="msg_pending_batch",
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

    def _try_concurrent_write_bumps_wal() -> bool:
        raw = sqlite3.connect(str(db_path), timeout=0)
        try:
            raw.execute("UPDATE sidecar_source_revision SET revision = revision + 1 WHERE id = 1")
            raw.commit()
            return True
        except sqlite3.OperationalError:
            return False
        finally:
            raw.close()

    with Session(engine) as session:
        pending = session.exec(select(PendingUsageEvent)).one()
        assert pending.id is not None

        async def _fake_validate(_assignments, _session):
            return [("anthropic", "u@x", [pending])]

        monkeypatch.setattr(
            fleet_pending_events, "_validate_pending_event_assignments", _fake_validate
        )
        monkeypatch.setattr(fleet_pending_events.audit_log, "record", lambda *_a, **_kw: None)

        delete_phase_probes: list[bool] = []

        def _probe_after_execute(_conn, _cursor, statement, _parameters, _context, _executemany):
            upper = statement.lstrip().upper()
            if upper.startswith("SELECT") and "PENDING_USAGE_EVENTS" in upper:
                delete_phase_probes.append(_try_concurrent_write_bumps_wal())

        event.listen(engine, "after_cursor_execute", _probe_after_execute)
        try:
            body = PendingEventBatchAssignment(
                assignments=[PendingEventAssignment(event_ids=[pending.id], account_id="u@x")]
            )
            result = asyncio.run(
                assign_pending_usage_events_batch(cast(Request, None), body, session, None)
            )
        finally:
            event.remove(engine, "after_cursor_execute", _probe_after_execute)

        assert result["assigned"] == 1
        assert delete_phase_probes, "expected refresh SELECT probe during batch delete phase"
        assert not any(delete_phase_probes), (
            f"concurrent write succeeded during pending refresh SELECT: {delete_phase_probes}"
        )
        assert session.exec(select(PendingUsageEvent)).all() == []
        promoted = session.exec(select(UsageEvent)).one()
        assert promoted.event_id == "msg_pending_batch"
        assert promoted.account_id == "u@x"
    engine.dispose()
