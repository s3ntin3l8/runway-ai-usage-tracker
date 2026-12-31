"""Writes that follow a read survive another connection's commit in between.

SQLite fails such a write at once with "database is locked" (busy_timeout is skipped).
See also `test_ingest_events_writer_reservation.py`.
"""

from __future__ import annotations

import time
from unittest.mock import AsyncMock

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import event, text
from sqlalchemy.exc import OperationalError
from sqlmodel import Session, SQLModel, select

from app.api.endpoints.fleet_ingest import _take_writer
from app.core import config, db
from app.core.db import create_sqlite_engine, get_session
from app.core.encryption import EncryptionService
from app.main import app
from app.models.db import (
    AuditLog,
    ClaudeRemoteSessionHint,
    CredentialTag,
    SidecarRegistry,
    SidecarSourceContribution,
)
from app.models.schemas_ingest import RemoteSessionHintIn
from app.services import claude_remote_sessions, sidecar_devices, source_controls
from app.services.audit_log import record_as
from app.services.collector_manager import manager
from app.services.credentials.tags import ParkedMapping
from app.services.fleet_registry import fleet_registry
from app.services.source_controls_rev import reserve_source_writes
from tests.fixtures.test_client import TestClient
from tests.integration.test_device_source_lifecycle import post, report

_HINT = RemoteSessionHintIn(
    session_id="cse_01AAAAAAAAAAAAAAAAAAAAAA",
    account_uuid="11111111-1111-4111-8111-111111111111",
    org_uuid="22222222-2222-4222-8222-222222222222",
)


@pytest.fixture
def engine(tmp_path):
    engine = create_sqlite_engine(f"sqlite:///{tmp_path / 'stale.db'}")
    SQLModel.metadata.create_all(engine)
    yield engine
    engine.dispose()


def _write_elsewhere(engine) -> None:
    with Session(engine) as other:
        other.execute(
            text("INSERT OR IGNORE INTO sidecar_source_revision (id, revision) VALUES (1, 1)")
        )
        other.execute(text("UPDATE sidecar_source_revision SET revision = revision + 1"))
        other.commit()


def _go_stale(session: Session, engine) -> None:
    session.execute(text("SELECT count(*) FROM sidecar_registry")).all()
    _write_elsewhere(engine)


def test_the_scenario_really_fails_without_ending_the_snapshot(engine):
    with Session(engine) as session:
        _go_stale(session, engine)
        with pytest.raises(OperationalError, match="database is locked"):
            reserve_source_writes(session)


def test_taking_the_writer_ends_a_stale_snapshot(engine):
    with Session(engine) as session:
        _go_stale(session, engine)
        _take_writer(session)
        session.commit()


def test_an_audit_row_survives_a_stale_snapshot(engine):
    with Session(engine) as session:
        _go_stale(session, engine)
        record_as(session, actor="admin", action="sidecar.update_now", target_id="dev-01")
    with Session(engine) as session:
        assert [row.action for row in session.exec(select(AuditLog)).all()] == [
            "sidecar.update_now"
        ]


def test_an_audit_row_after_a_queued_update_is_kept(engine):
    """The production case: `set_pending_update` refreshes its row after committing."""
    with Session(engine) as session:
        session.add(SidecarRegistry(sidecar_id="dev-01", hostname="dev-01"))
        session.commit()
        assert fleet_registry.set_pending_update("dev-01", session)
        _write_elsewhere(engine)
        record_as(session, actor="admin", action="sidecar.update_now", target_id="dev-01")
    with Session(engine) as session:
        assert len(session.exec(select(AuditLog)).all()) == 1


def test_an_audit_row_commits_together_with_the_callers_pending_change(engine):
    commits: list[int] = []
    with Session(engine) as session:
        event.listen(engine, "commit", lambda _conn: commits.append(1))
        session.add(SidecarRegistry(sidecar_id="dev-01", hostname="dev-01"))
        record_as(session, actor="admin", action="x", target_id=None)
    assert len(commits) == 1
    with Session(engine) as session:
        assert session.get(SidecarRegistry, "dev-01") is not None


def test_remote_session_hints_survive_a_stale_snapshot(engine):
    with Session(engine) as session:
        _go_stale(session, engine)
        assert claude_remote_sessions.upsert_hints(session, [_HINT], "mac") == 1
    with Session(engine) as session:
        assert len(session.exec(select(ClaudeRemoteSessionHint)).all()) == 1


def test_hints_written_between_the_read_and_the_writer_are_not_inserted_twice(engine, monkeypatch):
    real = reserve_source_writes

    def _another_host_first(session: Session) -> None:
        monkeypatch.setattr(claude_remote_sessions, "reserve_source_writes", real)
        with Session(engine) as other:
            claude_remote_sessions.upsert_hints(other, [_HINT], "other-mac")
        real(session)

    monkeypatch.setattr(claude_remote_sessions, "reserve_source_writes", _another_host_first)
    with Session(engine) as session:
        assert claude_remote_sessions.upsert_hints(session, [_HINT], "mac") == 0
        rows = session.exec(select(ClaudeRemoteSessionHint)).all()
        assert [row.sidecar_id for row in rows] == ["other-mac"]


def test_an_unchanged_hint_list_takes_no_writer(engine, monkeypatch):
    now = time.time()
    with Session(engine) as session:
        claude_remote_sessions.upsert_hints(session, [_HINT], "mac", now)
        monkeypatch.setattr(
            claude_remote_sessions,
            "reserve_source_writes",
            lambda _s: pytest.fail("a heartbeat without news must not take the writer"),
        )
        assert claude_remote_sessions.upsert_hints(session, [_HINT], "mac", now + 60) == 0


def test_a_check_in_stores_credentials_after_the_parked_check_went_stale(engine, monkeypatch):
    encryption = EncryptionService(Fernet.generate_key().decode())
    monkeypatch.setattr(sidecar_devices, "encryption_service", encryption)
    monkeypatch.setattr(source_controls, "encryption_service", encryption)
    monkeypatch.setattr(config.settings, "INGEST_API_KEY", "synthetic-shared")
    monkeypatch.setattr(db, "engine", engine)
    monkeypatch.setattr(manager, "reconcile_token_cache_from_durable_tags", AsyncMock())
    real = ParkedMapping.is_parked_account
    stale: list[int] = []
    with Session(engine) as session:
        monkeypatch.setitem(app.dependency_overrides, get_session, lambda: session)
        # A login the operator assigned is not pending, so the parked check runs.
        session.add(
            CredentialTag(
                provider_id="anthropic",
                credential_origin="keychain:Claude Code-credentials",
                account_id="u@x.com",
                set_by="admin",
            )
        )
        device, secret = sidecar_devices.enroll(session, "synthetic")
        session.commit()
        local = {
            "api_url": "https://runway.example",
            "device_api_url": "https://runway.example",
            "api_key": "synthetic-shared",  # pragma: allowlist secret
            "device_id": device.device_id,
            "device_key": secret,
        }

        def _another_write_after_the_check(self, *args):
            answer = real(self, *args)
            _go_stale(session, engine)
            stale.append(1)
            return answer

        monkeypatch.setattr(ParkedMapping, "is_parked_account", _another_write_after_the_check)
        client = TestClient(app)
        sources = {"sources": [report()]}
        assert (
            post(client, local, "/api/v1/fleet/source-sync", "source-sync", sources).status_code
            == 200
        )
        card = {
            "provider_id": "anthropic",
            "service_name": "Claude Code",
            "remaining": "Token",
            "unit": "oauth",
            "metadata": {
                "provider_id": "anthropic",
                "credential_origin": "keychain:Claude Code-credentials",
                "oauth_token": "synthetic-access",
                "oauth_read_only": "1",
                "keychain_consent": {
                    key: report()[key] for key in ("source_id", "revision", "generation")
                },
            },
        }
        payload = {"provider": "synthetic-sidecar", "sidecar_id": "x", "metrics": [card]}

        response = post(client, local, "/api/v1/fleet/ingest", "ingest", payload)

        assert response.status_code == 200, response.text
        assert stale
        assert session.exec(select(SidecarSourceContribution)).one()
