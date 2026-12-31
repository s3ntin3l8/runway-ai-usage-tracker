"""Fleet registry, check-in and manifest paths reserve SQLite's writer before reading.

SQLite in WAL mode fails a deferred transaction that read, then tries to write after
another connection committed, at once with "database is locked". Each read-then-write
path ends any open snapshot and reserves the writer as its first statement.
"""

from __future__ import annotations

import asyncio
import sqlite3
import time
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any, cast

import httpx
import pytest
from sqlalchemy import event, text
from sqlmodel import Session, SQLModel, select

from app.api.endpoints.fleet_credentials import (
    CredentialHealthObservation,
    CredentialManifestRequest,
    _record_manifest,
)
from app.api.endpoints.fleet_ingest import _retire_superseded_origins
from app.core.db import create_sqlite_engine, get_session
from app.main import app
from app.models.db import CredentialSource, SidecarRegistry
from app.services.credentials.sources import sidecar_source_id, touch_source
from app.services.fleet_registry import FleetRegistryService, fleet_registry
from tests.fixtures.test_client import TestClient
from tests.integration._fleet_credentials_helpers import (
    _ingest,
    _isolated_ingest_key,  # noqa: F401 — fixture
    _token_card,
)


def _file_engine(tmp_path):
    engine = create_sqlite_engine(f"sqlite:///{tmp_path / 'fleet.db'}")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as seed:
        seed.execute(
            text("INSERT OR IGNORE INTO sidecar_source_revision (id, revision) VALUES (1, 1)")
        )
        seed.commit()
    return engine


def _commit_concurrent_write(other: Session) -> None:
    other.execute(text("UPDATE sidecar_source_revision SET revision = revision + 1 WHERE id = 1"))
    other.commit()


def _seed_sidecar(engine, sidecar_id: str, *, pending_update: bool = False) -> None:
    now = datetime.now(UTC)
    with Session(engine) as seed:
        seed.add(
            SidecarRegistry(
                sidecar_id=sidecar_id,
                hostname=sidecar_id,
                last_seen=now,
                first_seen=now,
                pending_update=pending_update,
            )
        )
        seed.commit()


def test_set_pending_update_survives_commit_after_open_read_snapshot(tmp_path):
    engine = _file_engine(tmp_path)
    _seed_sidecar(engine, "host-1")
    service = FleetRegistryService()

    with Session(engine) as session, Session(engine) as other:
        session.execute(text("SELECT count(*) FROM sidecar_registry")).all()
        _commit_concurrent_write(other)

        row = service.set_pending_update("host-1", session)
        assert row is not None
        assert row.pending_update is True

    with Session(engine) as check:
        stored = check.get(SidecarRegistry, "host-1")
        assert stored is not None
        assert stored.pending_update is True
    engine.dispose()


def test_consume_pending_update_survives_commit_after_open_read_snapshot(tmp_path):
    engine = _file_engine(tmp_path)
    _seed_sidecar(engine, "host-1", pending_update=True)
    service = FleetRegistryService()

    with Session(engine) as session, Session(engine) as other:
        session.execute(text("SELECT count(*) FROM sidecar_registry")).all()
        _commit_concurrent_write(other)

        assert service.consume_pending_update("host-1", session) is True
        assert service.consume_pending_update("host-1", session) is False

    with Session(engine) as check:
        stored = check.get(SidecarRegistry, "host-1")
        assert stored is not None
        assert stored.pending_update is False
    engine.dispose()


def test_upsert_sidecar_survives_commit_after_open_read_snapshot(tmp_path):
    engine = _file_engine(tmp_path)
    _seed_sidecar(engine, "host-1")
    service = FleetRegistryService()

    with Session(engine) as session, Session(engine) as other:
        session.execute(text("SELECT count(*) FROM sidecar_registry")).all()
        _commit_concurrent_write(other)

        row = service.upsert_sidecar("host-1", "10.0.0.2", session, sidecar_version="2.0.0")
        assert row.last_ip == "10.0.0.2"
        assert row.ingest_count == 1
        assert row.sidecar_version == "2.0.0"

    with Session(engine) as check:
        stored = check.get(SidecarRegistry, "host-1")
        assert stored is not None
        assert stored.last_ip == "10.0.0.2"
        assert stored.ingest_count == 1
        assert stored.sidecar_version == "2.0.0"
    engine.dispose()


def test_consume_pending_update_without_pending_flag_takes_no_writer(tmp_path, monkeypatch):
    engine = _file_engine(tmp_path)
    _seed_sidecar(engine, "host-1")
    service = FleetRegistryService()
    reserved: list[Session] = []
    monkeypatch.setattr(
        "app.services.fleet_registry.reserve_source_writes",
        lambda session: reserved.append(session),
    )

    with Session(engine) as session:
        assert service.consume_pending_update("host-1", session) is False
        assert reserved == []
        # The session's read transaction holds no writer, so another connection writes at once.
        raw = sqlite3.connect(str(engine.url.database), timeout=0)
        try:
            raw.execute("UPDATE sidecar_source_revision SET revision = revision + 1 WHERE id = 1")
            raw.commit()
        finally:
            raw.close()
    engine.dispose()


def test_record_manifest_survives_commit_after_open_read_snapshot(tmp_path):
    engine = _file_engine(tmp_path)
    payload = CredentialManifestRequest(
        sidecar_id="laptop",
        observations=[
            CredentialHealthObservation(provider_id="zai", credential_origin="env:ZAI_API_KEY")
        ],
    )
    request = SimpleNamespace(state=SimpleNamespace())

    with Session(engine) as session, Session(engine) as other:
        session.execute(text("SELECT count(*) FROM credential_sources")).all()
        _commit_concurrent_write(other)

        _record_manifest(cast(Any, request), payload, session)
        session.commit()

    with Session(engine) as check:
        rows = check.exec(
            select(CredentialSource).where(CredentialSource.provider_id == "zai")
        ).all()
        assert [(row.account_id, row.credential_origin) for row in rows] == [
            ("default", "env:ZAI_API_KEY")
        ]
    engine.dispose()


def test_ingest_reconcile_rows_survives_commit_after_open_read_snapshot(tmp_path):
    engine = _file_engine(tmp_path)
    origin = "env:ZAI_API_KEY"
    card = _token_card("zai", origin, "zai-secret-key-value", "alice@example.com")

    def override_session():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = override_session
    client = TestClient(app)
    committed: list[str] = []

    def _commit_after_parked_read(
        _conn, _cursor, statement, _parameters, _context, _executemany
    ) -> None:
        upper = " ".join(statement.upper().split())
        if committed or "FROM PROVIDER_CONFIGS" not in upper or "ARCHIVED" not in upper:
            return
        other = Session(engine)
        try:
            other.execute(
                text("UPDATE sidecar_source_revision SET revision = revision + 1 WHERE id = 1")
            )
            other.commit()
            committed.append("committed")
        finally:
            other.close()

    try:
        first = _ingest(client, "laptop", [card])
        assert first.status_code == 200, first.text

        # A different body (same token) avoids the replay receipt, and keeps the token
        # already cached so the heartbeat reaches _reconcile_rows with the stale snapshot open.
        second_card = {**card, "service_name": "zai-heartbeat"}
        event.listen(engine, "after_cursor_execute", _commit_after_parked_read)
        try:
            second = _ingest(client, "laptop", [second_card])
        finally:
            event.remove(engine, "after_cursor_execute", _commit_after_parked_read)
    finally:
        app.dependency_overrides.clear()

    assert second.status_code == 200, second.text
    assert committed == ["committed"], "the parked read must trigger the concurrent commit"
    with Session(engine) as check:
        rows = check.exec(
            select(CredentialSource).where(CredentialSource.provider_id == "zai")
        ).all()
        assert [(row.account_id, row.credential_origin) for row in rows] == [
            ("alice@example.com", origin)
        ]
    engine.dispose()


@pytest.mark.asyncio
async def test_retire_superseded_origins_survives_commit_after_open_read_snapshot(tmp_path):
    engine = _file_engine(tmp_path)
    base = "path:/home/alice/.local/share/opencode/auth.json"
    old, new = f"{base}#aaaaaaaaaaaa", f"{base}#bbbbbbbbbbbb"
    with Session(engine) as seed:
        for origin in (old, new):
            touch_source(
                seed,
                provider_id="xai",
                account_id="grok@example.com",
                source_id=sidecar_source_id("laptop", origin),
                source_type="file",
                source_label="auth.json",
                credential_origin=origin,
                sidecar_id="laptop",
            )
        seed.commit()

    with Session(engine) as session, Session(engine) as other:
        session.execute(text("SELECT count(*) FROM credential_sources")).all()
        _commit_concurrent_write(other)

        await _retire_superseded_origins(
            session,
            "xai",
            sidecar_source_id("laptop", new),
            "laptop",
            new,
            "grok@example.com",
            [],
            [],
        )
        session.commit()

    with Session(engine) as check:
        rows = check.exec(
            select(CredentialSource).where(CredentialSource.provider_id == "xai")
        ).all()
        assert [row.credential_origin for row in rows] == [new]
    engine.dispose()


@pytest.mark.asyncio
async def test_parallel_update_requests_on_file_database_all_succeed(tmp_path):
    engine = _file_engine(tmp_path)
    sidecar_ids = [f"host-{i}" for i in range(4)]
    for sidecar_id in sidecar_ids:
        _seed_sidecar(engine, sidecar_id)

    def override_session():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = override_session

    def _slow_sidecar_read(_conn, _cursor, statement, _parameters, _context, _executemany) -> None:
        upper = statement.upper()
        if upper.lstrip().startswith("SELECT") and "FROM SIDECAR_REGISTRY" in upper:
            time.sleep(0.05)

    event.listen(engine, "after_cursor_execute", _slow_sidecar_read)
    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            responses = await asyncio.gather(
                *(
                    client.post(f"/api/v1/fleet/sidecars/{sidecar_id}/update")
                    for sidecar_id in sidecar_ids
                )
            )
            unknown = await client.post("/api/v1/fleet/sidecars/never-seen/update")
    finally:
        event.remove(engine, "after_cursor_execute", _slow_sidecar_read)
        app.dependency_overrides.clear()

    assert [response.status_code for response in responses] == [200, 200, 200, 200], [
        response.text for response in responses
    ]
    assert unknown.status_code == 404
    with Session(engine) as check:
        rows = {row.sidecar_id: row for row in check.exec(select(SidecarRegistry)).all()}
        assert {sidecar_id for sidecar_id in sidecar_ids if rows[sidecar_id].pending_update} == set(
            sidecar_ids
        )
        for sidecar_id in sidecar_ids:
            assert fleet_registry.consume_pending_update(sidecar_id, check) is True
            assert fleet_registry.consume_pending_update(sidecar_id, check) is False
    engine.dispose()


def test_delete_sidecar_endpoint_survives_commit_after_open_read_snapshot(tmp_path):
    engine = _file_engine(tmp_path)
    _seed_sidecar(engine, "legacy-host")

    def override_session():
        with Session(engine) as session:
            # Hold an open read snapshot, then let another connection commit
            # before the endpoint runs: it must end the snapshot and reserve
            # the writer ahead of the delete.
            session.execute(text("SELECT count(*) FROM sidecar_registry")).all()
            with Session(engine) as other:
                _commit_concurrent_write(other)
            yield session

    app.dependency_overrides[get_session] = override_session
    client = TestClient(app)
    try:
        response = client.delete("/api/v1/fleet/sidecars/legacy-host")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200, response.text
    with Session(engine) as check:
        assert check.get(SidecarRegistry, "legacy-host") is None
    engine.dispose()
