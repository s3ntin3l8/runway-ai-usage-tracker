"""A failed optional request must not retire that request's live cards (#1674)."""

from __future__ import annotations

from unittest.mock import AsyncMock

import httpx
import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.models.db import LatestUsageContribution
from app.services.collector_manager import CollectorManager
from app.services.collectors.kimi_coding import KimiCodingCollector
from app.services.collectors.ollama import OllamaCollector
from app.services.collectors.openrouter import OpenRouterCollector
from app.services.credentials.provider import CredentialMap, credential_provider
from app.services.poller import BackgroundPoller
from app.services.smart_collector import SmartCollector
from app.services.token_cache import TokenCache

ACCOUNT = "alice@example.com"


class _Upstream:
    """Answers each URL path from ``routes``; an exception value is raised."""

    def __init__(self, routes: dict):
        self.routes = routes

    def __call__(self, request: httpx.Request) -> httpx.Response:
        answer = self.routes[request.url.path.rsplit("/", 1)[-1]]
        if isinstance(answer, Exception):
            raise answer
        status, body = answer
        if isinstance(body, str):
            return httpx.Response(status, text=body)
        return httpx.Response(status, json=body)


@pytest.fixture
async def poller(monkeypatch):
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    cache = TokenCache()
    monkeypatch.setattr("app.services.poller.engine", engine)
    for module in ("collector_manager", "collector_failover"):
        monkeypatch.setattr(f"app.services.{module}.token_cache", cache)
    for module in ("openrouter", "kimi_coding", "ollama"):
        monkeypatch.setattr(f"app.services.collectors.{module}.token_cache", cache)
    monkeypatch.setattr(credential_provider, "get_credentials", lambda *_a: CredentialMap({}, {}))
    monkeypatch.setattr(credential_provider, "get_provider_api_key", lambda *_a, **_k: None)
    monkeypatch.setattr(credential_provider, "get_provider_session_cookie", lambda *_a, **_k: None)
    manager = CollectorManager()
    monkeypatch.setattr(manager, "_record_source_health", lambda *_args: None)
    monkeypatch.setattr(manager, "sync_collectors", AsyncMock())

    def start(collector, routes: dict):
        upstream = _Upstream(routes)
        manager._client = httpx.AsyncClient(transport=httpx.MockTransport(upstream))
        key = f"{collector.PROVIDER_ID}:{ACCOUNT}"
        manager.smart_collectors[key] = SmartCollector(collector, collector.PROVIDER_ID, ttl=0)

        async def poll() -> tuple[str, set[tuple[str, str]]]:
            cards = await manager.collect_all()
            BackgroundPoller._persist_poll(
                BackgroundPoller(), cards, manager.last_collection_outcomes
            )
            with Session(engine) as session:
                live = session.exec(select(LatestUsageContribution)).all()
            return manager.last_collection_outcomes[0]["state"], {
                (row.window_type, row.variant) for row in live
            }

        return upstream, poll

    yield start
    await manager.close()


def _key(limit: float | None) -> tuple[int, dict]:
    return 200, {"data": {"limit": limit, "usage": 4.0}}


@pytest.mark.parametrize(
    "failure",
    [httpx.ReadTimeout("slow"), (500, {})],
    ids=["timeout", "non-200"],
)
async def test_openrouter_keeps_the_key_limit_when_key_fails(poller, monkeypatch, failure):
    monkeypatch.setattr(credential_provider, "get_provider_api_key", lambda *_a, **_k: "sk-fake")
    upstream, poll = poller(
        OpenRouterCollector(account_id=ACCOUNT),
        {"credits": (200, {"data": {"total_credits": 10, "usage": 1}}), "key": _key(5.0)},
    )
    both = {("rolling", "Credits"), ("rolling", "Key Limit")}
    assert await poll() == ("complete", both)

    upstream.routes["key"] = failure
    assert await poll() == ("partial", both)

    # The limit really was removed: the next complete poll retires the card.
    upstream.routes["key"] = _key(None)
    assert await poll() == ("complete", {("rolling", "Credits")})


async def test_kimi_keeps_the_monthly_cards_when_stats_fail(poller, monkeypatch):
    monkeypatch.setattr(
        credential_provider, "get_provider_session_cookie", lambda *_a, **_k: "cookie"
    )
    stats = (
        200,
        {"subscriptionBalance": {"amountUsedRatio": 0.4, "kimiCodeUsedRatio": 0.1}},
    )
    usages = {
        "usages": [{"scope": "FEATURE_CODING", "limits": [{"detail": {"limit": 100, "used": 1}}]}]
    }
    upstream, poll = poller(
        KimiCodingCollector(account_id=ACCOUNT),
        {
            "GetUsages": (200, usages),
            "GetSubscriptionStats": stats,
            "GetSubscription": (200, {}),
        },
    )
    all_cards = {("session", "default"), ("monthly", "total"), ("monthly", "code")}
    assert await poll() == ("complete", all_cards)

    upstream.routes["GetSubscriptionStats"] = (400, {})
    assert await poll() == ("partial", all_cards)

    upstream.routes["GetSubscriptionStats"] = stats
    assert await poll() == ("complete", all_cards)


async def test_kimi_is_partial_when_one_strategy_fails(poller, monkeypatch):
    monkeypatch.setattr(credential_provider, "get_provider_api_key", lambda *_a, **_k: "sk-fake")
    monkeypatch.setattr(
        credential_provider, "get_provider_session_cookie", lambda *_a, **_k: "cookie"
    )
    upstream, poll = poller(
        KimiCodingCollector(account_id=ACCOUNT),
        {
            "usages": (200, {"usage": {"limit": 100, "used": 1}}),
            "me": (404, {}),
            "GetUsages": (200, {"usages": []}),
            "GetSubscriptionStats": (200, {"subscriptionBalance": {"amountUsedRatio": 0.4}}),
            "GetSubscription": (200, {}),
        },
    )
    both = {("weekly", "default"), ("monthly", "total")}
    assert await poll() == ("complete", both)

    upstream.routes["usages"] = (400, {})
    assert await poll() == ("partial", both)


async def test_ollama_keeps_the_allowance_when_only_the_web_fallback_answers(poller, monkeypatch):
    monkeypatch.setattr(credential_provider, "get_provider_api_key", lambda *_a, **_k: "sk-fake")
    monkeypatch.setattr(
        credential_provider, "get_provider_session_cookie", lambda *_a, **_k: "session=abc"
    )
    balance = (200, {"included": {"balance_usd": 5, "allowance_usd": 60}})
    upstream, poll = poller(
        OllamaCollector(account_id=ACCOUNT),
        {
            "balance": balance,
            "settings": (200, {}),
            "profile": (404, {}),
            "dashboard": (200, '<span id="extra-usage-balance">$3.00</span>'),
        },
    )
    assert await poll() == ("complete", {("monthly", "allowance")})

    upstream.routes["balance"] = (400, {})
    assert await poll() == ("partial", {("monthly", "allowance"), ("rolling", "credits")})

    upstream.routes["balance"] = balance
    assert await poll() == ("complete", {("monthly", "allowance")})
