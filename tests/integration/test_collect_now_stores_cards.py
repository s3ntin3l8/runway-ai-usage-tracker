"""A manual "collect now" stores what it fetched, so the fleet view serves it (#1676)."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import pytest
from sqlmodel import Session, SQLModel, create_engine, select

from app.core.cache import cache_clear
from app.core.config import settings
from app.core.db import get_session
from app.main import app
from app.models.db import LatestUsageContribution
from app.services.accumulator import upsert_latest_usage
from app.services.collector_manager import manager
from app.services.collectors.base import BaseCollector
from app.services.poller import poller
from app.services.smart_collector import SmartCollector
from tests.fixtures.test_client import TestClient

ACCOUNT = "alice@example.com"
KEY = f"openrouter:{ACCOUNT}"


def _card(remaining: str, *, account: str = ACCOUNT, provider: str = "openrouter") -> dict:
    return {
        "provider_id": provider,
        "account_id": account,
        "service_name": "OpenRouter",
        "icon": "O",
        "window_type": "credits",
        "remaining": remaining,
        "unit": "USD",
        "reset": "—",
        "health": "good",
        "pace": "Stable",
        "data_source": "api",
    }


class _Collector(BaseCollector):
    PROVIDER_ID = "openrouter"
    COMPLETE_SNAPSHOT = True

    def __init__(self):
        super().__init__(account_id=ACCOUNT)
        self.remaining = "$90.00"
        self.fail = False
        self.gate = asyncio.Event()
        self.gate.set()
        self.fetched = asyncio.Event()

    async def _primary_strategy(self, _client):
        return []

    def _fallback_strategies(self):
        return []

    async def _error_handler(self):
        return []

    async def is_configured(self) -> bool:
        return True

    async def collect(self, _client):
        if self.fail:
            raise RuntimeError("upstream is down")
        self.fetched.set()
        return [_card(self.remaining)]


@pytest.fixture
def engine(monkeypatch, tmp_path):
    # A file, not a shared in-memory connection: the write runs in a thread of its own.
    engine = create_engine(
        f"sqlite:///{tmp_path / 'runway.db'}", connect_args={"check_same_thread": False}
    )
    SQLModel.metadata.create_all(engine)
    monkeypatch.setattr("app.services.poller.engine", engine)

    def _session():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = _session
    cache_clear()
    yield engine
    app.dependency_overrides.pop(get_session, None)
    cache_clear()
    engine.dispose()


@pytest.fixture
def collector(monkeypatch, engine):
    collector = _Collector()
    smart = SmartCollector(collector, "OpenRouter", ttl=0, error_retry_delay=0)
    monkeypatch.setattr(manager, "smart_collectors", {KEY: smart})
    monkeypatch.setattr(manager, "sync_collectors", AsyncMock())
    monkeypatch.setattr(manager, "_record_source_health", lambda *_args: None)
    monkeypatch.setattr(manager, "_record_server_sources", lambda *_args: None)
    return collector


def _served(client: TestClient) -> list[str]:
    response = client.get("/api/v1/usage/fleet")
    assert response.status_code == 200
    return [
        card["remaining"]
        for entry in response.json()["fleet"]
        if entry["provider_id"] == "openrouter"
        for card in [entry["critical_gauge"], *entry["secondary_limits"]]
    ]


def test_collect_now_is_served_by_usage(collector):
    client = TestClient(app)
    assert client.post("/api/v1/usage/collect/openrouter").status_code == 200
    assert _served(client) == ["$90.00"]

    collector.remaining = "$10.00"
    assert client.post("/api/v1/usage/collect/openrouter").json()["cards"] == 1

    assert _served(client) == ["$10.00"]


def test_failed_collect_now_keeps_stored_cards(collector):
    client = TestClient(app)
    client.post("/api/v1/usage/collect/openrouter")

    collector.fail = True
    assert client.post("/api/v1/usage/collect/openrouter").status_code == 200

    assert _served(client) == ["$90.00"]


def test_collect_now_leaves_accounts_it_did_not_ask_alone(engine, collector):
    with Session(engine) as session:
        upsert_latest_usage(
            session,
            _card("$5.00", account="bob@example.com", provider="anthropic"),
            source_id="server:anthropic",
        )
        session.commit()
        row = session.exec(select(LatestUsageContribution)).one()
        row.updated_at = datetime.now(UTC) - timedelta(hours=2)
        session.add(row)
        session.commit()

    TestClient(app).post("/api/v1/usage/collect/openrouter")

    with Session(engine) as session:
        other = session.exec(
            select(LatestUsageContribution).where(
                LatestUsageContribution.provider_id == "anthropic"
            )
        ).one()
    assert not json.loads(other.card_json)["collection_failing"]


class _SlowCollector(_Collector):
    """Another provider's collector, which keeps a poll open."""

    PROVIDER_ID = "anthropic"

    async def collect(self, _client):
        self.fetched.set()
        await self.gate.wait()
        return []


async def test_poll_fetched_before_collect_now_cannot_overwrite_it(engine, collector):
    slow = _SlowCollector()
    slow.gate = asyncio.Event()
    manager.smart_collectors[f"anthropic:{ACCOUNT}"] = SmartCollector(slow, "Anthropic", ttl=0)
    poll = asyncio.create_task(poller.poll_now())
    # The poll has OpenRouter's old answer and waits for the other provider.
    await asyncio.wait_for(asyncio.gather(collector.fetched.wait(), slow.fetched.wait()), 5)
    collector.remaining = "$10.00"
    manual = asyncio.create_task(poller.collect_now("openrouter"))
    # Without the lock it finishes here, and the poll then overwrites it.
    await asyncio.wait([manual], timeout=0.5)
    slow.gate.set()
    await asyncio.gather(poll, manual)

    with Session(engine) as session:
        stored = session.exec(
            select(LatestUsageContribution).where(
                LatestUsageContribution.provider_id == "openrouter"
            )
        ).one()
    assert "$10.00" in stored.card_json


def test_github_logout_stores_the_collected_cards(monkeypatch, tmp_path, engine):
    token_file = tmp_path / "github_oauth.json"
    token_file.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(settings, "GITHUB_OAUTH_PATH", str(token_file))
    collect_now = AsyncMock(return_value=[])
    monkeypatch.setattr(poller, "collect_now", collect_now)

    response = TestClient(app).post("/api/v1/auth/github/logout")

    assert response.status_code == 200
    collect_now.assert_awaited_once_with("github")
