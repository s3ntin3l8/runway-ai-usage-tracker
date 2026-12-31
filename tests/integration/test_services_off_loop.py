"""Behaviour of the services whose database work runs in threads (#1484).

The autouse loop guard fails any of these that queries on the event loop thread. A file
database gives each thread its own connection, as in the app.
"""

import asyncio
import importlib
import sqlite3
import threading
from unittest.mock import AsyncMock

import httpx
import pytest
from sqlmodel import Session, SQLModel, select

from app.core.db import create_sqlite_engine
from app.models.db import CredentialSource, ProviderConfig, SystemConfig
from app.services.collector_manager import CollectorManager
from app.services.collectors.base import BaseCollector
from app.services.collectors.kimi_coding import KimiCodingCollector
from app.services.identity_lock import identity_lock, manual_config_lock
from app.services.poller import _SLEEP_INTERVAL, BackgroundPoller
from app.services.token_cache import TokenCache

ACCOUNT = "person@example.com"
KEY = "placeholder-key"  # pragma: allowlist secret


@pytest.fixture
def engine(monkeypatch, tmp_path):
    monkeypatch.setattr("sqlmodel.Session", Session)
    engine = create_sqlite_engine(f"sqlite:///{tmp_path / 'services.db'}")
    SQLModel.metadata.create_all(engine)
    monkeypatch.setattr("app.core.db.engine", engine)
    monkeypatch.setattr("app.services.poller.engine", engine)
    monkeypatch.setattr("app.services.poller.Session", Session)
    yield engine
    engine.dispose()


@pytest.fixture
def cache(monkeypatch):
    cache = TokenCache()
    monkeypatch.setattr("app.services.collector_manager.token_cache", cache)
    return cache


def _seed(engine, *rows) -> None:
    with Session(engine) as session:
        for row in rows:
            session.add(row)
        session.commit()


def _signal_on_lock(monkeypatch, target: str) -> asyncio.Event:
    """Set when the code under test asks for the lock the test holds: it then blocks."""
    module, name = target.rsplit(".", 1)
    real = getattr(importlib.import_module(module), name)
    asked = asyncio.Event()

    def _lock() -> asyncio.Lock:
        asked.set()
        return real()

    monkeypatch.setattr(target, _lock)
    return asked


def _pasted_key() -> ProviderConfig:
    config = ProviderConfig(provider_id="deepseek", account_id=ACCOUNT)
    config.api_key = KEY  # a property over the encrypted column
    return config


@pytest.mark.asyncio
async def test_sync_publishes_a_pasted_key_with_its_source_preference(engine, cache):
    _seed(engine, _pasted_key(), SystemConfig(default_poll_interval_seconds=123))
    manager = CollectorManager()

    await manager.sync_collectors(force=True)

    [candidate] = await cache.get_source_candidates("deepseek", ACCOUNT)
    assert candidate["source_id"] == f"config:deepseek:{ACCOUNT}"
    assert manager.smart_collectors[f"deepseek:{ACCOUNT}"].ttl == 123


@pytest.mark.asyncio
async def test_a_key_removed_while_a_sync_waits_is_not_published(engine, cache, monkeypatch):
    _seed(engine, _pasted_key())
    manager = CollectorManager()

    async with manual_config_lock():  # what a delete holds across its commit and eviction
        at_lock = _signal_on_lock(monkeypatch, "app.services.collector_manager.manual_config_lock")
        sync = asyncio.create_task(manager.sync_collectors(force=True))
        await asyncio.wait_for(at_lock.wait(), 5)
        assert not sync.done()

        def _delete() -> None:
            with Session(engine) as session:
                session.delete(session.exec(select(ProviderConfig)).one())
                session.commit()

        await asyncio.to_thread(_delete)
    await sync

    assert await cache.get_source_candidates("deepseek", ACCOUNT) == []


@pytest.mark.asyncio
async def test_health_recorded_while_a_sync_reads_is_not_overwritten(engine, cache, monkeypatch):
    _seed(
        engine,
        CredentialSource(
            provider_id="gemini",
            account_id=ACCOUNT,
            source_id="sidecar:a",
            source_type="file",
            source_label="host",
        ),
    )
    manager = CollectorManager()
    load = manager._load_source_snapshot
    loop = asyncio.get_running_loop()

    def _load_then_record():
        snapshot = load()  # read before the outcome below
        recorded = threading.Event()

        def _apply() -> None:
            manager._apply_source_health("gemini", [(ACCOUNT, "sidecar:a", "auth_failed", None)])
            recorded.set()

        loop.call_soon_threadsafe(_apply)
        assert recorded.wait(5)
        return snapshot

    monkeypatch.setattr(manager, "_load_source_snapshot", _load_then_record)

    await manager.sync_collectors(force=True)

    assert manager._credential_source_state[("gemini", ACCOUNT)]["sidecar:a"][0] == "auth_failed"


@pytest.mark.asyncio
async def test_a_poll_writes_only_while_it_holds_the_identity_lock(engine, monkeypatch):
    manager = CollectorManager()
    monkeypatch.setattr(manager, "collect_all", AsyncMock(return_value=[]))
    monkeypatch.setattr("app.services.poller.manager", manager)
    poller = BackgroundPoller()
    persisted: list[bool] = []
    monkeypatch.setattr(
        poller, "_persist_poll", lambda cards, outcomes: persisted.append(True) or ([], [])
    )

    async with identity_lock():
        at_lock = _signal_on_lock(monkeypatch, "app.services.poller.identity_lock")
        poll = asyncio.create_task(poller.poll_now())
        await asyncio.wait_for(at_lock.wait(), 5)
        assert persisted == []
    await poll

    assert persisted == [True]


@pytest.mark.asyncio
async def test_the_poll_loop_reads_its_interval_and_wake_restores_it(engine, monkeypatch):
    _seed(engine, SystemConfig(default_poll_interval_seconds=600))
    poller = BackgroundPoller()
    monkeypatch.setattr(poller, "poll_now", AsyncMock())

    poller.start()
    try:
        async with asyncio.timeout(5):
            while poller._interval != 600:
                await asyncio.sleep(0.01)
    finally:
        await poller.stop()

    poller._interval = _SLEEP_INTERVAL
    poller.wake()  # called from coroutines: it must not query
    assert poller._interval == 600


def test_recording_source_health_holds_the_writer_from_its_first_read(engine, monkeypatch):
    """A commit between the read and the write would fail the upgrade (SQLITE_BUSY_SNAPSHOT)."""
    _seed(
        engine,
        CredentialSource(
            provider_id="gemini",
            account_id=ACCOUNT,
            source_id="sidecar:a",
            source_type="file",
            source_label="host",
        ),
    )
    blocked: list[str] = []

    def _record(row, health):  # runs between the read and the write
        other = sqlite3.connect(engine.url.database, timeout=0.05)
        try:
            other.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as exc:
            blocked.append(str(exc))
        finally:
            other.close()
        row.health = health

    monkeypatch.setattr("app.services.credentials.sources.record_source_result", _record)

    CollectorManager()._record_source_health("gemini", ACCOUNT, {"sidecar:a": "healthy"})

    assert blocked == ["database is locked"]


class _TimingOut(BaseCollector):
    PROVIDER_ID = "fixture"
    STRATEGIES = {"api": ("API", "_api")}

    async def _api(self, client):
        raise httpx.ConnectTimeout("slow")

    async def _error_handler(self):
        return []

    async def _primary_strategy(self, client):
        return []

    def _fallback_strategies(self):
        return []


@pytest.mark.asyncio
@pytest.mark.parametrize("collector_class", [_TimingOut, KimiCodingCollector])
async def test_a_strategy_error_is_recorded_off_the_loop(engine, monkeypatch, collector_class):
    recorded: list[bool] = []

    def _record(_session, **_kwargs):
        with pytest.raises(RuntimeError):
            asyncio.get_running_loop()
        recorded.append(True)

    monkeypatch.setattr("app.services.error_events.record_provider_error", _record)
    collector = collector_class()
    failing, *others = [method.__name__ for method, _id in collector.resolve_strategies()]
    for name in others:
        monkeypatch.setattr(collector, name, AsyncMock(return_value=[]))
    monkeypatch.setattr(collector, failing, AsyncMock(side_effect=httpx.ConnectTimeout("slow")))
    monkeypatch.setattr(collector, "_error_handler", AsyncMock(return_value=[]))

    async with httpx.AsyncClient() as client:
        await collector.collect(client)

    assert recorded


@pytest.mark.asyncio
async def test_refreshing_a_durable_source_writes_off_the_loop(monkeypatch):
    cache = TokenCache()
    cache._source_cache = {
        "anthropic": {ACCOUNT: {"s": ({"oauth_token": "old"}, {"durable_source": True}, 0.0)}}
    }
    calls: list[str] = []

    def _replace(*args):
        with pytest.raises(RuntimeError):
            asyncio.get_running_loop()
        calls.append(args[1])
        return True

    monkeypatch.setattr("app.services.source_controls.replace_cached_source", _replace)
    monkeypatch.setattr(cache, "_reload_durable_unlocked", AsyncMock())
    monkeypatch.setattr(cache, "_clear_expired_unlocked", AsyncMock())

    await cache.store("anthropic", {"oauth_token": "new"}, account_id=ACCOUNT, source_id="s")

    assert calls == ["s"]
