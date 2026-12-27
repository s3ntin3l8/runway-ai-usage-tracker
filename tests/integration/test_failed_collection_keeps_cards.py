"""A poll that collects nothing must not retire the account's live cards (#1654)."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.models.db import LatestUsageContribution
from app.services.collector_manager import CollectorManager
from app.services.collectors.base import BaseCollector
from app.services.poller import BackgroundPoller
from app.services.smart_collector import SmartCollector
from app.services.token_cache import TokenCache

ACCOUNT = "alice@example.com"
KEY = f"openrouter:{ACCOUNT}"


class _Collector(BaseCollector):
    PROVIDER_ID = "openrouter"
    COMPLETE_SNAPSHOT = True

    def __init__(self):
        super().__init__(account_id=ACCOUNT)
        self.hang = False

    async def _primary_strategy(self, _client):
        return []

    def _fallback_strategies(self):
        return []

    async def _error_handler(self):
        return []

    async def is_configured(self) -> bool:
        return True

    async def collect(self, _client):
        if self.hang:
            await asyncio.Event().wait()
        return [
            {
                "provider_id": self.PROVIDER_ID,
                "account_id": ACCOUNT,
                "service_name": "OpenRouter",
                "window_type": window,
                "remaining": "50%",
                "data_source": "api",
            }
            for window in ("credits", "key_limit")
        ]


@pytest.fixture
async def setup(monkeypatch):
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    cache = TokenCache()
    await cache.store(
        "openrouter",
        {"api_key": "fake"},  # pragma: allowlist secret
        account_id=ACCOUNT,
        source_id="only",
        source_metadata={"enabled": True, "priority": 0},
    )
    manager = CollectorManager()
    monkeypatch.setattr("app.services.poller.engine", engine)
    monkeypatch.setattr("app.services.collector_manager.token_cache", cache)
    monkeypatch.setattr("app.services.collector_failover.token_cache", cache)
    monkeypatch.setattr("app.services.collector_failover.SOURCE_BUDGET_SECONDS", 0.2)
    monkeypatch.setattr(manager, "_record_source_health", lambda *_args: None)
    monkeypatch.setattr(manager, "sync_collectors", AsyncMock())
    collector = _Collector()
    manager.smart_collectors[KEY] = SmartCollector(collector, "OpenRouter", ttl=0)

    async def poll() -> tuple[str, int]:
        cards = await manager.collect_all()
        BackgroundPoller._persist_poll(BackgroundPoller(), cards, manager.last_collection_outcomes)
        with Session(engine) as session:
            live = session.exec(select(LatestUsageContribution)).all()
        return manager.last_collection_outcomes[0]["state"], len(live)

    yield manager, collector, poll
    await manager.close()


async def test_a_source_over_budget_keeps_the_cards(setup):
    _manager, collector, poll = setup
    assert await poll() == ("complete", 2)

    collector.hang = True
    assert await poll() == ("failed", 2)


async def test_disabling_every_source_keeps_the_cards(setup):
    manager, _collector, poll = setup
    assert await poll() == ("complete", 2)

    manager.credential_source_preferences = {("openrouter", ACCOUNT): {"only": (False, 0)}}
    assert await poll() == ("skipped", 2)
