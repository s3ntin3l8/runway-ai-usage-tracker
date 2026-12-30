"""An outage or a rejected key is a failed poll, not a healthy card (#1657)."""

from __future__ import annotations

from unittest.mock import AsyncMock

import httpx
import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.core.strings import truncate_string
from app.models.db import LatestUsageContribution
from app.services import auth_failures
from app.services.collector_manager import CollectorManager
from app.services.collectors.kimi_coding import KimiCodingCollector
from app.services.collectors.zai import ZaiCollector
from app.services.poller import BackgroundPoller
from app.services.smart_collector import SmartCollector
from app.services.token_cache import TokenCache

ACCOUNT = "alice@example.com"

ZAI_OK = {
    "code": 200,
    "success": True,
    "data": {
        "planName": "Pro",
        "limits": [
            {"type": "TOKENS_LIMIT", "usage": 100, "currentValue": 10, "unit": 3, "number": 5},
            {"type": "TIME_LIMIT", "usage": 100, "currentValue": 10, "unit": 1, "number": 30},
        ],
    },
}
KIMI_OK = {
    "usages": [
        {
            "scope": "FEATURE_CODING",
            "detail": {"limit": "100", "used": "10"},
            "limits": [{"detail": {"limit": "100", "used": "10"}}],
        }
    ]
}

PROVIDERS = [
    pytest.param(ZaiCollector, {"api_key": "fake"}, ZAI_OK, id="zai"),  # pragma: allowlist secret
    pytest.param(KimiCodingCollector, {"session_cookie": "fake.jwt.value"}, KIMI_OK, id="kimi"),
]


@pytest.fixture
def engine(monkeypatch):
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    monkeypatch.setattr("app.services.poller.engine", engine)
    return engine


async def _setup(monkeypatch, engine, collector_cls, tokens):
    """A manager polling one real collector against a provider that answers `reply`."""
    cache = TokenCache()
    provider = collector_cls.PROVIDER_ID
    await cache.store(
        provider,
        tokens,
        account_id=ACCOUNT,
        source_id="only",
        source_metadata={"enabled": True, "priority": 0},
    )
    for target in (
        "app.services.token_cache.token_cache",
        "app.services.collectors.kimi_coding.token_cache",
        "app.services.collector_manager.token_cache",
        "app.services.collector_failover.token_cache",
    ):
        monkeypatch.setattr(target, cache)
    for name in ("get_provider_api_key", "get_provider_session_cookie"):
        monkeypatch.setattr(
            f"app.services.credentials.provider.credential_provider.{name}",
            lambda *_args, **_kwargs: None,
        )

    reply: dict = {}

    def handler(_request):
        return httpx.Response(reply["status"], json=reply.get("body", {}))

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    manager = CollectorManager()
    monkeypatch.setattr(manager, "_record_source_health", lambda *_args: None)
    monkeypatch.setattr(manager, "sync_collectors", AsyncMock())
    monkeypatch.setattr(manager, "_get_client", AsyncMock(return_value=client))
    smart = SmartCollector(collector_cls(account_id=ACCOUNT), provider, ttl=0, error_retry_delay=0)
    manager.smart_collectors[f"{provider}:{ACCOUNT}"] = smart

    async def poll(status: int, body: dict | None = None):
        reply.update(status=status, body=body or {})
        cards = await manager.collect_all()
        BackgroundPoller._persist_poll(BackgroundPoller(), cards, manager.last_collection_outcomes)
        with Session(engine) as session:
            live = session.exec(select(LatestUsageContribution)).all()
        return manager.last_collection_outcomes[0]["state"], sorted(c.window_type for c in live)

    return manager, client, smart, poll


@pytest.mark.parametrize(("collector_cls", "tokens", "ok_body"), PROVIDERS)
async def test_outage_then_rejected_key_keeps_the_cards(
    monkeypatch, engine, collector_cls, tokens, ok_body
):
    manager, client, smart, poll = await _setup(monkeypatch, engine, collector_cls, tokens)
    try:
        state, live = await poll(200, ok_body)
        assert (state, len(live)) == ("complete", 2)

        auth_failures.reset()
        provider = collector_cls.PROVIDER_ID

        assert await poll(503) == ("failed", live)
        assert smart.last_collection_reason == (
            "API unavailable" if collector_cls is ZaiCollector else "API Collection Failed"
        )
        assert auth_failures.flagged_accounts(provider) == set()

        assert await poll(401) == ("failed", live)
        assert smart.last_collection_reason == (
            "API key rejected"
            if collector_cls is ZaiCollector
            # error_card truncates the detail, which is what becomes the reason
            else truncate_string(
                "Kimi auth token invalid or expired — re-login at kimi.com/code", 40
            )
        )
        assert auth_failures.flagged_accounts(provider) == {ACCOUNT}
    finally:
        await client.aclose()
        await manager.close()
