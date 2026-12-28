"""Turning off every collection strategy stops collection and keeps the cards (#1709)."""

from __future__ import annotations

import inspect
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from sqlmodel import Session, select

from app.models.db import LatestUsage, ProviderConfig
from app.services.collector_manager import CollectorManager, verifier_key
from app.services.poller import BackgroundPoller
from app.services.token_cache import token_cache
from tests.fixtures.test_client import TestClient
from tests.integration._multi_account_provider_config_helpers import (
    _admin_headers,
    _seed_latest_usage,
    client_fixture,  # noqa: F401 — fixture
    session_fixture,  # noqa: F401 — fixture
)

REGISTRY = CollectorManager().collector_registry
WITH_STRATEGIES = sorted(p for p, (cls, _n, _t) in REGISTRY.items() if cls.STRATEGIES)
# A new Claude account is named by its member's email, a Console one by its organization.
ACCOUNTS = {
    "anthropic": "member@example.com",
    "anthropic_console": "11111111-1111-4111-8111-111111111111",
}


def _put(client: TestClient, provider_id: str, strategies: list[dict]) -> None:
    r = client.put(
        f"/api/v1/system/provider-config/{provider_id}/{ACCOUNTS.get(provider_id, 'default')}",
        json={"collection_strategies": strategies},
        headers=_admin_headers(),
    )
    assert r.status_code == 200, r.text


def _row(session: Session, provider_id: str) -> ProviderConfig:
    session.expire_all()
    return session.exec(
        select(ProviderConfig).where(ProviderConfig.provider_id == provider_id)
    ).one()


def _saved(client: TestClient, provider_id: str) -> list[dict] | None:
    providers = client.get("/api/v1/system/provider-configs").json()["providers"]
    return next(p for p in providers if p["provider_id"] == provider_id)["collection_strategies"]


async def _synced_manager(session: Session) -> CollectorManager:
    """A manager that read the saved rows through ``sync_collectors``."""
    manager = CollectorManager()
    # The shared fixtures replace ``sqlmodel.Session`` with a mock that reads no rows.
    with (
        patch("app.core.db.engine", session.get_bind()),
        patch("sqlmodel.Session", Session),
    ):
        await manager.sync_collectors(force=True)
    return manager


@pytest.mark.parametrize("provider_id", WITH_STRATEGIES)
@pytest.mark.parametrize("empty_list", [False, True], ids=["toggled_off", "empty_list"])
async def test_disabling_every_strategy_requests_nothing_and_keeps_cards(
    client: TestClient, session: Session, provider_id: str, empty_list: bool
):
    cls = REGISTRY[provider_id][0]
    account_id = ACCOUNTS.get(provider_id, "default")
    _seed_latest_usage(session, provider_id, account_id)
    _put(
        client,
        provider_id,
        [] if empty_list else [{"id": s_id, "enabled": False} for s_id in cls.STRATEGIES],
    )

    if account_id != "default":
        # An account-keyed collector is only spawned for an account with credentials.
        await token_cache.store(provider_id, {"api_key": "test"}, account_id=account_id)
    manager = await _synced_manager(session)
    key = f"{provider_id}:{account_id}"
    smart = manager.smart_collectors[key]
    collector = smart.collector
    assert collector.all_strategies_disabled()

    methods = {entry[1] for entry in cls.STRATEGIES.values()} | {"_primary_strategy"}
    spies = {name: AsyncMock(return_value=[]) for name in methods}
    with (
        patch.multiple(collector, **spies),
        patch.object(httpx.AsyncClient, "send", new_callable=AsyncMock) as send,
    ):
        async with httpx.AsyncClient() as http:
            assert await manager._collect_with_semaphore(key, http) == []
            assert await collector.collect(http) == []
            assert await smart.collect(http) == []

    send.assert_not_awaited()
    assert [name for name, spy in spies.items() if spy.await_count] == []
    assert smart.last_collection_state == "skipped"

    outcome = {
        "provider_id": provider_id,
        "account_id": account_id,
        "source_id": f"server:{provider_id}",
        "state": smart.last_collection_state,
        "reason": smart.last_collection_reason,
    }
    with patch("app.services.poller.engine", session.get_bind()):
        BackgroundPoller()._persist_poll([], [outcome])
    session.expire_all()
    assert session.exec(select(LatestUsage).where(LatestUsage.provider_id == provider_id)).all()


@pytest.mark.parametrize(
    "rows,disabled",
    [
        ({"a@example.com": []}, True),
        ({"a@example.com": [], "b@example.com": None}, False),
        ({"default": None, "a@example.com": []}, False),
    ],
    ids=["every_account_off", "one_account_on", "default_row_decides"],
)
async def test_identity_verifier_follows_account_keyed_toggles(
    client: TestClient, session: Session, rows: dict, disabled: bool
):
    for account_id, strategies in rows.items():
        row = ProviderConfig(provider_id="chatgpt", account_id=account_id)
        row.strategies = strategies
        session.add(row)
    session.commit()
    await token_cache.store(
        "chatgpt",
        {"cookie": "test"},
        account_id="default",
        source_id="sidecar:host:cookie",
        source_metadata={
            "identity_pending": True,
            "sidecar_id": "host",
            "credential_origin": "cookie",
        },
    )

    manager = await _synced_manager(session)

    verifier = manager.smart_collectors[verifier_key("chatgpt")].collector
    assert verifier.all_strategies_disabled() is disabled


@pytest.mark.parametrize("provider_id", WITH_STRATEGIES)
def test_empty_list_is_stored_as_all_disabled_and_read_back_per_strategy(
    client: TestClient, session: Session, provider_id: str
):
    _put(client, provider_id, [])

    assert _row(session, provider_id).strategies == []
    saved = _saved(client, provider_id)
    assert saved is not None
    assert {s["id"] for s in saved} == set(REGISTRY[provider_id][0].STRATEGIES)
    assert not any(s["enabled"] for s in saved)


def test_missing_list_and_unsupported_ids_keep_the_defaults(client: TestClient, session: Session):
    _put(client, "chatgpt", [{"id": "no-such-strategy", "enabled": False}])
    row = _row(session, "chatgpt")

    assert row.strategies is None
    assert _saved(client, "chatgpt") is None
    collector = REGISTRY["chatgpt"][0]()
    collector.apply_strategy_config(row.strategies)
    assert not collector.all_strategies_disabled()
    assert [s for _m, s in collector.resolve_strategies()] == list(collector.STRATEGIES)


def test_provider_without_strategies_cannot_be_disabled_by_an_empty_list(
    client: TestClient, session: Session
):
    _put(client, "openrouter", [])

    assert _row(session, "openrouter").strategies is None
    collector = REGISTRY["openrouter"][0]()
    collector.apply_strategy_config([])
    assert not collector.all_strategies_disabled()


@pytest.mark.parametrize("provider_id", sorted(REGISTRY))
def test_fallback_strategies_is_synchronous(provider_id: str):
    assert not inspect.iscoroutinefunction(REGISTRY[provider_id][0]._fallback_strategies)
