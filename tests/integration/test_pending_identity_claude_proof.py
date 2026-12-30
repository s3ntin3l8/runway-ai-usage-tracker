"""Claude proof, poller, manager and desktop-oauth tests. Moved from test_pending_identity_verification.py."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest
from sqlmodel import Session, select

from app.models.db import CredentialSource
from app.services.collector_manager import CollectorManager
from app.services.credentials.tags import CredentialTagRepo
from tests.integration._pending_identity_helpers import (
    BOB,
    CLAUDE_COOKIE,
    CLAUDE_ORG,
    CLAUDE_USAGE,
    SIDECAR,
    _claude_web,
    _outcome,
    _seed,
    _verifier,
    _verify,
    world_fixture,  # noqa: F401 — fixture
)


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["replace", "remove", "reassign"])
async def test_claude_proof_is_revalidated_after_collector_returns(world, change):
    engine, cache = world
    source_id = await _seed(
        world, "anthropic", "cookie:anthropic/session", {"cookie_sessionKey": CLAUDE_COOKIE}
    )
    manager = CollectorManager()
    key = _verifier(manager, "anthropic")
    smart = manager.smart_collectors[key]
    collect = smart.collect

    async def interleaved(client):
        result = await collect(client)
        if change == "replace":
            await cache.store(
                "anthropic",
                {"cookie_sessionKey": "different-session"},
                account_id=source_id,
                source_id=source_id,
                source_metadata={"identity_pending": True},
            )
        elif change == "remove":
            await cache.remove_source("anthropic", source_id, source_id)

            def _delete_row() -> None:
                with Session(engine) as session:
                    session.delete(
                        session.exec(
                            select(CredentialSource).where(CredentialSource.source_id == source_id)
                        ).one()
                    )
                    session.commit()

            await asyncio.to_thread(_delete_row)
        else:

            def _reassign() -> None:
                with Session(engine) as session:
                    source = session.exec(
                        select(CredentialSource).where(CredentialSource.source_id == source_id)
                    ).one()
                    source.account_id = "operator@example.com"
                    CredentialTagRepo.set_tag(
                        session,
                        provider_id="anthropic",
                        credential_origin=source.credential_origin,
                        account_id="operator@example.com",
                        sidecar_id=SIDECAR,
                        set_by="operator",
                    )
                    session.add(source)
                    session.commit()

            await asyncio.to_thread(_reassign)
        return result

    smart.collect = interleaved
    async with httpx.AsyncClient(transport=httpx.MockTransport(_claude_web())) as client:
        result = await manager._collect_with_source_failover(key, client, {})
    assert result == []
    with Session(engine) as session:
        tag = CredentialTagRepo.get(
            session,
            provider_id="anthropic",
            credential_origin="cookie:anthropic/session",
            sidecar_id=SIDECAR,
        )
        assert tag is None or tag.account_id != "bob@example.com"


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["replace", "remove", "reassign", "organization"])
async def test_poller_revalidates_claude_proof_after_manager_returns(world, monkeypatch, change):
    from app.models.db import LatestUsage, ProviderConfig
    from app.services.poller import BackgroundPoller

    engine, cache = world
    source_id = await _seed(
        world,
        "anthropic",
        "cookie:anthropic/chrome/Default/store#aaaaaaaaaaaa",
        {"cookie_sessionKey": CLAUDE_COOKIE},
    )
    manager = CollectorManager()
    manager.collector_registry = {"anthropic": manager.collector_registry["anthropic"]}
    manager._client = httpx.AsyncClient(
        transport=httpx.MockTransport(_claude_web()),
        event_hooks={"response": [cache.observe_response]},
    )
    collect_all = manager.collect_all

    async def late_change():
        result = await collect_all()
        # Real semaphore stamping + collect_all flattening preserve the private proof.
        assert result and getattr(result[0], "claude_source_proof", None) is not None
        assert "claude_source_proof" not in json.dumps(result)
        if change == "replace":
            await cache.store(
                "anthropic",
                {"cookie_sessionKey": "replacement-cookie"},
                account_id=BOB,
                source_id=source_id,
            )
        elif change == "remove":
            await cache.remove_source("anthropic", BOB, source_id)

        def _change_rows() -> None:
            with Session(engine) as session:
                if change == "remove":
                    session.delete(session.exec(select(CredentialSource)).one())
                elif change == "reassign":
                    source = session.exec(select(CredentialSource)).one()
                    source.account_id = "operator@example.com"
                    session.add(source)
                elif change == "organization":
                    config = session.exec(select(ProviderConfig)).one()
                    config.claude_organization_id = "22222222-2222-4222-8222-222222222222"
                    session.add(config)
                session.commit()

        await asyncio.to_thread(_change_rows)
        return result

    monkeypatch.setattr(manager, "collect_all", late_change)
    monkeypatch.setattr("app.services.poller.manager", manager)
    monkeypatch.setattr("app.services.poller.engine", engine)
    try:
        await BackgroundPoller().poll_now()
        with Session(engine) as session:
            assert session.exec(select(LatestUsage)).all() == []
    finally:
        await manager.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("config_state", ["missing", "unbound"])
async def test_poller_proof_validation_leaves_the_account_config_unchanged(
    world, monkeypatch, config_state
):
    """Read validation is pure: the poller commits its session, so a check that created a
    config row or bound an organization would persist it. A missing or unbound row still
    validates; only promotion, selection or publication binds."""
    from app.models.db import LatestUsage, ProviderConfig
    from app.services.poller import BackgroundPoller

    engine, cache = world
    await _seed(
        world,
        "anthropic",
        "cookie:anthropic/chrome/Default/store#aaaaaaaaaaaa",
        {"cookie_sessionKey": CLAUDE_COOKIE},
    )
    manager = CollectorManager()
    manager.collector_registry = {"anthropic": manager.collector_registry["anthropic"]}
    manager._client = httpx.AsyncClient(
        transport=httpx.MockTransport(_claude_web()),
        event_hooks={"response": [cache.observe_response]},
    )
    collect_all = manager.collect_all

    async def config_changes_after_collection():
        result = await collect_all()
        assert result and result[0].claude_source_proof.organization_id == CLAUDE_ORG

        def _change_config() -> None:
            with Session(engine) as session:
                config = session.exec(select(ProviderConfig)).one()
                if config_state == "missing":
                    session.delete(config)
                else:
                    config.claude_organization_id = None
                    session.add(config)
                session.commit()

        await asyncio.to_thread(_change_config)
        return result

    monkeypatch.setattr(manager, "collect_all", config_changes_after_collection)
    monkeypatch.setattr("app.services.poller.manager", manager)
    monkeypatch.setattr("app.services.poller.engine", engine)
    try:
        await BackgroundPoller().poll_now()
        with Session(engine) as session:
            configs = session.exec(select(ProviderConfig)).all()
            if config_state == "missing":
                assert configs == []
            else:
                assert [c.claude_organization_id for c in configs] == [None]
            assert [row.account_id for row in session.exec(select(LatestUsage)).all()] == [BOB]
    finally:
        await manager.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "change,fallback",
    [
        ("replace", False),
        ("remove", False),
        ("reassign", False),
        ("organization", False),
        ("replace", True),
    ],
)
async def test_manager_rejected_regular_claude_poll_preserves_last_good(
    world, monkeypatch, change, fallback
):
    from app.models.db import LatestUsage, LatestUsageContribution, ProviderConfig
    from app.services.poller import BackgroundPoller

    engine, cache = world
    origin = "cookie:anthropic/chrome/Default/store#aaaaaaaaaaaa"
    source_id = await _seed(world, "anthropic", origin, {"cookie_sessionKey": CLAUDE_COOKIE})
    manager = CollectorManager()
    manager.collector_registry = {"anthropic": manager.collector_registry["anthropic"]}

    def upstream(request):
        if request.url.path.endswith("/usage"):
            return httpx.Response(
                200,
                json={
                    "five_hour": {
                        "utilization": 50
                        if "fallback-cookie" in request.headers.get("cookie", "")
                        else 10
                    }
                },
            )
        return _claude_web()(request)

    manager._client = httpx.AsyncClient(
        transport=httpx.MockTransport(upstream), event_hooks={"response": [cache.observe_response]}
    )
    monkeypatch.setattr("app.services.poller.manager", manager)
    monkeypatch.setattr("app.services.poller.engine", engine)
    try:
        poller = BackgroundPoller()
        await poller.poll_now()
        await manager.sync_collectors(force=True)

        with Session(engine) as session:
            assert len(session.exec(select(LatestUsageContribution)).all()) == 1
        if fallback:
            fallback_origin = "cookie:anthropic/chrome/Other/store#bbbbbbbbbbbb"
            fallback_id = "sidecar:z-fallback"
            with Session(engine) as session:
                session.add(
                    CredentialSource(
                        provider_id="anthropic",
                        account_id=BOB,
                        source_id=fallback_id,
                        source_type="cookie",
                        source_label=SIDECAR,
                        sidecar_id=SIDECAR,
                        credential_origin=fallback_origin,
                        priority=1,
                    )
                )
                CredentialTagRepo.set_tag(
                    session,
                    provider_id="anthropic",
                    credential_origin=fallback_origin,
                    account_id=BOB,
                    sidecar_id=SIDECAR,
                    set_by="identity_verification",
                )
                session.commit()
            await cache.store(
                "anthropic",
                {"cookie_sessionKey": "fallback-cookie"},
                account_id=BOB,
                source_id=fallback_id,
                source=SIDECAR,
                source_metadata={
                    "source_type": "cookie",
                    "sidecar_id": SIDECAR,
                    "credential_origin": fallback_origin,
                    "identity_pending": False,
                    "priority": 1,
                },
            )
            await manager.sync_collectors(force=True)
        smart = manager.smart_collectors[f"anthropic:{BOB}"]
        collect = smart.collect
        changed = False

        async def interleaved(client):
            nonlocal changed
            result = await collect(client)
            if changed:
                return result
            changed = True
            if change == "replace":
                await cache.store(
                    "anthropic",
                    {"cookie_sessionKey": "replacement-cookie"},
                    account_id=BOB,
                    source_id=source_id,
                )
            elif change == "remove":
                await cache.remove_source("anthropic", BOB, source_id)

            def _change_rows() -> None:
                with Session(engine) as session:
                    if change in ("remove", "reassign"):
                        source = session.exec(
                            select(CredentialSource).where(CredentialSource.source_id == source_id)
                        ).one()
                        if change == "remove":
                            session.delete(source)
                        else:
                            source.account_id = "operator@example.com"
                            session.add(source)
                    elif change == "organization":
                        config = session.exec(select(ProviderConfig)).one()
                        config.claude_organization_id = "22222222-2222-4222-8222-222222222222"
                        session.add(config)
                    session.commit()

            await asyncio.to_thread(_change_rows)
            return result

        monkeypatch.setattr(smart, "collect", interleaved)
        await poller.poll_now()
        outcome = next(o for o in manager.last_collection_outcomes if o["account_id"] == BOB)
        assert outcome["state"] == ("complete" if fallback else "skipped")
        with Session(engine) as session:
            rows = session.exec(select(LatestUsageContribution)).all()
            assert len(rows) == 1
            assert json.loads(rows[0].card_json)["used_value"] == (50 if fallback else 10)
            latest = session.exec(select(LatestUsage)).one()
            assert json.loads(latest.card_json)["used_value"] == (50 if fallback else 10)
    finally:
        await manager.close()


@pytest.mark.asyncio
async def test_desktop_oauth_promotes_all_accounts_and_protects_rotated_cards(world):
    engine, cache = world
    accounts = {
        "access-a": ("11111111-1111-4111-8111-111111111111", "alice@example.com"),
        "access-b": ("22222222-2222-4222-8222-222222222222", "bob@example.com"),
    }
    sources = []
    for token, (uuid, _email) in accounts.items():
        sid = await _seed(
            world,
            "anthropic",
            f"keychain:Claude Desktop/oauth/{uuid}",
            {
                "oauth_token": token,
                "oauth_read_only": "1",
                "oauth_account_uuid": uuid,
                "expiry_date": "4102444800000",
            },
        )
        sources.append(sid)

    def upstream(request):
        token = request.headers["authorization"].removeprefix("Bearer ")
        uuid, email = accounts[token]
        if request.url.path.endswith("/profile"):
            return httpx.Response(200, json={"account": {"uuid": uuid, "email": email}})
        assert request.method == "GET" and request.url.path.endswith("/usage")
        return httpx.Response(200, json=CLAUDE_USAGE)

    manager = CollectorManager()
    key = _verifier(manager, "anthropic")
    async with httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as client:
        for _ in sources:
            cards = await manager._collect_with_source_failover(key, client, {})
            assert cards and all(getattr(c, "claude_source_proof", None) for c in cards)
    assert await cache.get_pending_sources("anthropic") == []
    for sid, (token, (_uuid, email)) in zip(sources, accounts.items(), strict=True):
        account, tag = _outcome(engine, "anthropic", sid)
        assert account == email and tag.account_id == email
        candidates = await cache.get_source_candidates("anthropic", email)
        assert candidates[0]["tokens"]["oauth_token"] == token
    with Session(engine) as session:
        assert all(manager.claude_card_proof_valid(session, c) for c in cards)
    proof = cards[0].claude_source_proof
    await cache.store(
        "anthropic",
        {"oauth_token": "rotated", "oauth_read_only": "1"},
        account_id=proof.account_id,
        source_id=proof.source_id,
    )
    with Session(engine) as session:
        assert not manager.claude_card_proof_valid(session, cards[0])


@pytest.mark.asyncio
async def test_desktop_profile_success_quota_denial_stays_pending_and_other_source_works(world):
    engine, cache = world
    uuid = "11111111-1111-4111-8111-111111111111"
    bad = await _seed(
        world,
        "anthropic",
        "keychain:Claude Desktop/oauth/bad",
        {"oauth_token": "bad", "oauth_account_uuid": uuid, "oauth_read_only": "1"},
    )
    good = await _seed(
        world,
        "anthropic",
        "keychain:Claude Desktop/oauth/good",
        {"oauth_token": "good", "oauth_account_uuid": uuid, "oauth_read_only": "1"},
    )

    def upstream(request):
        if request.url.path.endswith("/profile"):
            return httpx.Response(200, json={"account": {"uuid": uuid, "email": BOB}})
        return httpx.Response(
            403 if request.headers["authorization"] == "Bearer bad" else 200, json=CLAUDE_USAGE
        )

    cards = await _verify("anthropic", upstream)
    assert cards
    assert _outcome(engine, "anthropic", good)[0] == BOB
    assert _outcome(engine, "anthropic", bad)[1] is None
    assert [p["source_id"] for p in await cache.get_pending_sources("anthropic")] == [bad]
