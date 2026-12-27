"""Poll interval and 429 backoff for collectors fed by stored credential sources."""

from __future__ import annotations

import time
from typing import Any

import pytest

from app.services.collector_manager import CollectorManager
from app.services.smart_collector import SmartCollector
from app.services.token_cache import TokenCache

KEY = "openrouter:alice@example.com"


class _Collector:
    PROVIDER_ID = "openrouter"
    account_id = "alice@example.com"
    credential_account_id = "alice@example.com"
    account_label = None

    def __init__(self, cache: TokenCache):
        self.cache = cache
        self.calls: list[str] = []
        self.limited: set[str] = set()
        self.last_retry_after: float | None = None

    async def is_configured(self) -> bool:
        return True

    async def reset(self) -> None:
        pass

    async def collect(self, _client) -> list[dict[str, Any]]:
        tokens = await self.cache.get(self.PROVIDER_ID, self.account_id)
        value = tokens["api_key"] if tokens else "env"
        self.calls.append(value)
        if value in self.limited:
            self.last_retry_after = 3600
            return [{"remaining": "ERR", "error_type": "rate_limited", "data_source": "error"}]
        return [{"remaining": value, "data_source": "api", "account_id": self.account_id}]


@pytest.fixture
async def world(monkeypatch):
    cache = TokenCache()
    monkeypatch.setattr("app.services.collector_manager.token_cache", cache)
    monkeypatch.setattr("app.services.collector_failover.token_cache", cache)
    manager = CollectorManager()
    monkeypatch.setattr(manager, "_record_source_health", lambda *_args: None)
    monkeypatch.setattr(manager, "_record_server_sources", lambda *_args: None)
    manager.last_sync_time = time.time()  # keep the hand-made collector
    collector = _Collector(cache)
    manager.smart_collectors[KEY] = SmartCollector(collector, "OpenRouter", ttl=300)
    yield manager, collector, cache
    await manager.close()


async def _store(cache: TokenCache, source_id: str, value: str, priority: int = 0) -> None:
    await cache.store(
        "openrouter",
        {"api_key": value},  # pragma: allowlist secret — fake value
        account_id="alice@example.com",
        source_id=source_id,
        source_metadata={"enabled": True, "priority": priority},
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("sourced", [False, True])
@pytest.mark.parametrize("rate_limited", [False, True])
async def test_five_polls_make_one_upstream_call(world, sourced, rate_limited):
    manager, collector, cache = world
    if sourced:
        await _store(cache, "one", "first")
    if rate_limited:
        collector.limited = {"first", "env"}

    results = [await manager.collect_all() for _ in range(5)]

    assert len(collector.calls) == 1
    if rate_limited:
        assert all(cards[0]["error_type"] == "rate_limited" for cards in results)
        assert manager.last_collection_outcomes[0]["state"] == "failed"
    else:
        assert all(cards[0]["remaining"] == results[0][0]["remaining"] for cards in results)
        assert manager.last_collection_outcomes[0]["state"] == "cached"
        assert "[Cached" in results[-1][0]["detail"]


@pytest.mark.asyncio
async def test_rate_limit_outlives_the_poll_interval_and_another_source_is_tried(world):
    manager, collector, cache = world
    manager.smart_collectors[KEY].ttl = 0
    await _store(cache, "one", "first", 0)
    await _store(cache, "two", "second", 1)
    collector.limited = {"first"}

    for _ in range(3):
        cards = await manager.collect_all()
        assert cards[0]["remaining"] == "second"

    assert collector.calls == ["first", "second", "second", "second"]


@pytest.mark.asyncio
async def test_backoff_serves_only_the_limited_sources_own_last_answer(world):
    manager, collector, cache = world
    manager.smart_collectors[KEY].ttl = 0
    await _store(cache, "one", "first")
    await manager.collect_all()
    collector.limited = {"first"}

    for _ in range(3):
        cards = await manager.collect_all()
        assert cards[0]["remaining"] == "first"
        assert "[Cached" in cards[0]["detail"]
        assert manager.last_collection_outcomes[0]["state"] == "failed"
    assert collector.calls == ["first", "first"]

    # A replaced credential starts clean: no backoff, and no answer of the old one.
    collector.limited = {"other"}
    await _store(cache, "one", "other")
    cards = await manager.collect_all()
    assert cards[0]["error_type"] == "rate_limited"
    assert collector.calls[-1] == "other"


@pytest.mark.asyncio
async def test_changed_credential_fetches_at_once(world):
    manager, collector, cache = world
    await _store(cache, "one", "first")
    await manager.collect_all()
    await _store(cache, "one", "rotated")

    cards = await manager.collect_all()

    assert cards[0]["remaining"] == "rotated"
    assert collector.calls == ["first", "rotated"]


@pytest.mark.asyncio
@pytest.mark.parametrize("rate_limited", [False, True])
@pytest.mark.parametrize("action", ["collect", "reset", "force"])
async def test_manual_actions_fetch_at_once(world, rate_limited, action):
    manager, collector, cache = world
    await _store(cache, "one", "first")
    if rate_limited:
        collector.limited = {"first"}
    await manager.collect_all()

    if action == "collect":
        await manager.collect_one("openrouter")
    else:
        if action == "reset":
            await manager.reset_collector("openrouter")
        else:
            manager.forget_source_memory()
        await manager.collect_all()

    assert collector.calls == ["first", "first"]


@pytest.mark.asyncio
async def test_removed_sources_do_not_answer_for_the_fallback_credential(world):
    manager, collector, cache = world
    await _store(cache, "one", "first")
    await manager.collect_all()
    await cache.reset()

    cards = await manager.collect_all()

    assert cards[0]["remaining"] == "env"
