"""The server's own claude.ai session is collected, end to end (#724).

From the environment variable through the proof, the account, the collector sync and the
failover loop to a published card, with Claude served at the HTTP layer.
"""

from __future__ import annotations

import httpx
import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.models.db import CredentialSource, ProviderConfig
from app.services import claude_server_sources
from app.services.claude_server_sources import ENV_VARIABLE, env_source_id
from app.services.collector_manager import CollectorManager

COOKIE = "sk-ant-sid01-env-sample"  # pragma: allowlist secret
ORG = "22222222-2222-4222-8222-222222222222"
ACCOUNT = "person@example.com"


def _claude_ai(request: httpx.Request) -> httpx.Response:
    if request.url.path == "/api/account":
        return httpx.Response(200, json={"email_address": ACCOUNT})
    if request.url.path == "/api/organizations":
        return httpx.Response(200, json=[{"uuid": ORG, "name": "Org"}])
    if request.url.path == f"/api/organizations/{ORG}/usage":
        return httpx.Response(
            200,
            json={
                "five_hour": {"utilization": 12, "resets_at": "2026-11-29T05:00:00+00:00"},
                "seven_day": {"utilization": 30, "resets_at": "2026-12-03T05:00:00+00:00"},
            },
        )
    return httpx.Response(404, json={})


@pytest.fixture
def engine(monkeypatch):
    # The suite-wide ``mock_db_session`` fixture replaces ``sqlmodel.Session``; the
    # services import it at call time, so put the real class back for this test.
    monkeypatch.setattr("sqlmodel.Session", Session)
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    monkeypatch.setattr("app.core.db.engine", engine)
    return engine


@pytest.mark.asyncio
async def test_the_environment_session_is_collected_under_its_proven_account(
    engine, monkeypatch, claude_proof
):
    monkeypatch.setenv(ENV_VARIABLE, COOKIE)
    claude_proof.identity = ACCOUNT
    claude_proof.organization_id = ORG
    claude_proof.account_label = ACCOUNT
    manager = CollectorManager()
    manager.smart_collectors = {}

    await manager.sync_collectors(force=True)
    task = claude_server_sources._state.task
    assert task is not None
    await task

    key = f"anthropic:{ACCOUNT}"
    assert key in manager.smart_collectors
    async with httpx.AsyncClient(transport=httpx.MockTransport(_claude_ai)) as client:
        cards = await manager._collect_with_semaphore(key, client)

    quota = [card for card in cards if card.get("remaining") != "ERR"]
    assert quota, cards
    assert {card.get("input_source") for card in quota} == {"server"}
    with Session(engine) as session:
        source = session.exec(
            select(CredentialSource).where(CredentialSource.source_id == env_source_id())
        ).one()
        assert (source.account_id, source.health) == (ACCOUNT, "healthy")
        assert source.last_success_at is not None

    # The server-source bookkeeping a `default` collector runs keeps the row where the
    # proof filed it: an env credential is never pulled back under `default`.
    CollectorManager._record_server_sources("anthropic", "default", None)
    with Session(engine) as session:
        rows = session.exec(
            select(CredentialSource).where(CredentialSource.source_id == env_source_id())
        ).all()
        assert [row.account_id for row in rows] == [ACCOUNT]
        assert session.exec(select(ProviderConfig)).one().account_id == ACCOUNT
    await manager.close()
