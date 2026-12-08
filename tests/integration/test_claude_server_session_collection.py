"""The server's own claude.ai session is collected, end to end (#724).

From the environment variable through the proof, the account, the collector sync and the
failover loop to a published card, with Claude served at the HTTP layer.
"""

from __future__ import annotations

import httpx
import pytest
from sqlmodel import Session, SQLModel, select

from app.core.db import create_sqlite_engine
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
def engine(monkeypatch, tmp_path):
    # The suite-wide ``mock_db_session`` fixture replaces ``sqlmodel.Session``; the
    # services import it at call time, so put the real class back for this test.
    monkeypatch.setattr("sqlmodel.Session", Session)
    # A file database: each thread gets its own connection, as in the app. One shared
    # connection lets a thread closing its session roll back another thread's transaction.
    engine = create_sqlite_engine(f"sqlite:///{tmp_path / 'env.db'}")
    SQLModel.metadata.create_all(engine)
    monkeypatch.setattr("app.core.db.engine", engine)
    yield engine
    engine.dispose()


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


PERSONAL = "33333333-3333-4333-8333-333333333333"


def _two_organizations(request: httpx.Request) -> httpx.Response:
    """A member of two organizations (#1427), each with its own usage."""
    if request.url.path == "/api/organizations":
        return httpx.Response(
            200, json=[{"uuid": ORG, "name": "Team"}, {"uuid": PERSONAL, "name": "Personal"}]
        )
    if request.url.path == f"/api/organizations/{PERSONAL}/usage":
        return httpx.Response(
            200,
            json={
                "five_hour": {"utilization": 77, "resets_at": "2026-11-29T05:00:00+00:00"},
                "seven_day": {"utilization": 88, "resets_at": "2026-12-03T05:00:00+00:00"},
            },
        )
    return _claude_ai(request)


async def _collect(manager: CollectorManager, key: str) -> list[dict]:
    async with httpx.AsyncClient(transport=httpx.MockTransport(_two_organizations)) as client:
        return await manager._collect_with_semaphore(key, client)


def _quota(cards: list[dict]) -> list[dict]:
    return [card for card in cards if card.get("remaining") != "ERR"]


def _bind(engine, organization_id: str) -> None:
    with Session(engine) as session:
        row = session.exec(select(ProviderConfig)).one()
        row.claude_organization_id = organization_id
        session.add(row)
        session.commit()


@pytest.mark.asyncio
async def test_an_unchosen_environment_session_of_several_organizations_publishes_nothing(
    engine, monkeypatch, claude_proof
):
    """No usage from an organization nobody chose: claude.ai's first is not the account's."""
    monkeypatch.setenv(ENV_VARIABLE, COOKIE)
    claude_proof.identity = ACCOUNT
    claude_proof.account_label = ACCOUNT
    claude_proof.organizations = [{"id": ORG, "name": "Team"}, {"id": PERSONAL, "name": "P"}]
    manager = CollectorManager()
    manager.smart_collectors = {}
    await manager.sync_collectors(force=True)
    assert claude_server_sources._state.task is not None
    await claude_server_sources._state.task
    key = f"anthropic:{ACCOUNT}"

    cards = await _collect(manager, key)

    assert _quota(cards) == []
    assert "Choose an organization in Settings" in str(cards), cards

    # Once the operator chooses, the cards are that organization's usage.
    _bind(engine, PERSONAL)
    cards = await _collect(manager, key)
    quota = _quota(cards)
    assert quota, cards
    assert {card.get("input_source") for card in quota} == {"server"}
    assert max(float(card.get("used_value") or 0) for card in quota) >= 77
    await manager.close()


@pytest.mark.asyncio
async def test_an_unchosen_pasted_session_of_several_organizations_publishes_nothing(
    engine, claude_proof
):
    """A cookie saved in Settings is collected through its own config source the same way."""
    with Session(engine) as session:
        row = ProviderConfig(provider_id="anthropic", account_id=ACCOUNT, enabled=True)
        row.session_cookie = COOKIE
        session.add(row)
        session.commit()
    manager = CollectorManager()
    manager.smart_collectors = {}
    await manager.sync_collectors(force=True)
    key = f"anthropic:{ACCOUNT}"
    assert key in manager.smart_collectors

    cards = await _collect(manager, key)

    assert _quota(cards) == []
    assert "Choose an organization in Settings" in str(cards), cards
    await manager.close()


@pytest.mark.asyncio
async def test_a_partly_answered_session_says_so_instead_of_publishing_nothing(
    engine, monkeypatch, claude_proof
):
    """One organization answered 5xx: none is proven the account's, and the card says why."""
    monkeypatch.setenv(ENV_VARIABLE, COOKIE)
    claude_proof.identity = ACCOUNT
    claude_proof.account_label = ACCOUNT
    manager = CollectorManager()
    manager.smart_collectors = {}
    await manager.sync_collectors(force=True)
    assert claude_server_sources._state.task is not None
    await claude_server_sources._state.task

    def partly(request: httpx.Request) -> httpx.Response:
        if request.url.path == f"/api/organizations/{PERSONAL}/usage":
            return httpx.Response(502, json={})
        return _two_organizations(request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(partly)) as client:
        cards = await manager._collect_with_semaphore(f"anthropic:{ACCOUNT}", client)

    assert _quota(cards) == []
    assert "answered in part" in str(cards), cards
    await manager.close()
