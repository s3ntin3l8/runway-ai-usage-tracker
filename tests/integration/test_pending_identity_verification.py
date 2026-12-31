"""The server verifies Anthropic / ChatGPT credentials a sidecar couldn't identify (#460).

Runs the real verifier path (``CollectorManager._collect_with_source_failover`` on an
``identity-pending`` collector) against an isolated DB and a mocked upstream, so the promotion
(DB row, durable tag, cache slot) is exercised end to end.
"""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest
from sqlmodel import Session, select

from app.models.db import PendingCredentialTag
from app.services.collector_manager import CollectorManager
from app.services.collectors import chatgpt
from app.services.credentials.tags import CredentialTagRepo
from app.services.smart_collector import SmartCollector
from tests.integration._pending_identity_helpers import (
    BOB,
    CHATGPT_BEARER,
    CHATGPT_COOKIE,
    CHATGPT_USAGE,
    CLAUDE_COOKIE,
    CLAUDE_ORG,
    CLAUDE_USAGE,
    SIDECAR,
    _chatgpt,
    _claude_web,
    _outcome,
    _seed,
    _verifier,
    _verify,
    world_fixture,  # noqa: F401 — fixture
)

OTHER = "server-owner@example.com"

CLAUDE_OAUTH = "sk-ant-oat01-fake-oauth"  # pragma: allowlist secret
SERVER_BEARER = "server-owner-bearer"  # pragma: allowlist secret


@pytest.mark.asyncio
@pytest.mark.parametrize("writer_outcome", ["commit", "rollback"])
async def test_world_workers_see_only_committed_rows_of_another_transaction(world, writer_outcome):
    """Manager workers need the independent SQLite transactions used in production.

    A worker never reads another worker's uncommitted row, and the writer alone decides
    whether that row survives: its commit keeps it, its own rollback discards it. (With a
    shared StaticPool connection a reader could roll back the writer's work instead.)
    """
    engine, _ = world
    with Session(engine) as writer:
        writer.add(
            PendingCredentialTag(
                sidecar_id=SIDECAR, provider_id="anthropic_console", credential_origin="uncommitted"
            )
        )
        writer.flush()

        def read_in_worker():
            with Session(engine) as reader:
                return reader.exec(select(PendingCredentialTag)).all()

        observed = await asyncio.to_thread(read_in_worker)
        if writer_outcome == "commit":
            writer.commit()
        else:
            writer.rollback()
    with Session(engine) as reader:
        persisted = reader.exec(select(PendingCredentialTag)).all()
    expected = 1 if writer_outcome == "commit" else 0
    assert (len(observed), len(persisted)) == (0, expected)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "provider,slot",
    [("anthropic", "source"), ("anthropic_console", "source"), ("chatgpt", "default")],
)
async def test_seed_uses_ingest_pending_slot(world, provider, slot):
    """Claude files a pending bundle under its own source id; everyone else under default."""
    _engine, cache = world
    source_id = await _seed(world, provider, f"cookie:{provider}/store#aaaaaaaaaaaa", {})
    pending = await cache.get_pending_sources(provider)
    assert pending[0]["account_slot"] == (source_id if slot == "source" else "default")


# --- Anthropic ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_pending_claude_cookie_is_verified_and_promoted_to_its_email(world):
    """Anthropic files a pending bundle under its source id, not ``default``: the verifier
    must still find it, and move it from that slot."""
    engine, cache = world
    origin = "cookie:anthropic/session"
    source_id = await _seed(world, "anthropic", origin, {"cookie_sessionKey": CLAUDE_COOKIE})
    assert [s["source_id"] for s in await cache.get_pending_sources("anthropic")] == [source_id]

    await _verify("anthropic", _claude_web())

    account, tag = _outcome(engine, "anthropic", source_id)
    assert account == BOB
    assert tag is not None and tag.set_by == "identity_verification" and tag.sidecar_id == SIDECAR
    from app.models.db import ProviderConfig

    with Session(engine) as session:
        config = session.exec(select(ProviderConfig)).one()
        # Initial automatic promotion is authorized to bind the proved organization.
        assert (config.account_id, config.claude_organization_id) == (BOB, CLAUDE_ORG)
    promoted = await cache.get_source_candidates("anthropic", BOB)
    assert [c["source_id"] for c in promoted] == [source_id]
    assert promoted[0]["identity_pending"] is False
    assert await cache.get_pending_sources("anthropic") == []


@pytest.mark.asyncio
async def test_a_pinned_claude_cookie_is_not_verified_as_the_servers_own_cli_login(
    world, monkeypatch, tmp_path
):
    """The server host's ``~/.claude`` login belongs to another account: a pinned bundle must
    be identified by its own credential only."""
    engine, cache = world
    cli = tmp_path / ".claude" / ".credentials.json"
    cli.parent.mkdir()
    cli.write_text(
        json.dumps(
            {
                "claudeAiOauth": {"accessToken": "cli-access", "refreshToken": "cli-rt"},
                "oauthAccount": {"emailAddress": OTHER},
            }
        )
    )
    # Even a planted login in the server host's home is never consulted.
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("RUNWAY_CONFIG_DIR", str(tmp_path / "runway-config"))
    source_id = await _seed(
        world, "anthropic", "cookie:anthropic/session", {"cookie_sessionKey": CLAUDE_COOKIE}
    )

    await _verify("anthropic", _claude_web())

    assert _outcome(engine, "anthropic", source_id)[0] == BOB


def _claude_oauth(seen: list[httpx.Request], *, profile_status: int = 200, email: str = BOB):
    """Usage works; the profile names the holder; the organization names an admin."""

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path == "/api/oauth/usage":
            return httpx.Response(200, json=CLAUDE_USAGE)
        if request.url.path == "/api/oauth/profile":
            if profile_status != 200:
                return httpx.Response(profile_status, json={"error": "forbidden"})
            return httpx.Response(200, json={"account": {"email": email, "full_name": "Bob"}})
        if request.url.path == "/v1/organizations/me":
            return httpx.Response(200, json={"name": "Org", "contact_email": "admin@example.com"})
        return httpx.Response(404)

    return handler


@pytest.mark.asyncio
async def test_a_pending_claude_oauth_token_is_identified_by_its_own_profile(world):
    """The holder's profile names them, not the organization's contact (which may be an admin)."""
    engine, cache = world
    source_id = await _seed(
        world, "anthropic", "env:CLAUDE_CODE_OAUTH_TOKEN", {"oauth_token": CLAUDE_OAUTH}
    )
    seen: list[httpx.Request] = []

    await _verify("anthropic", _claude_oauth(seen))

    account, tag = _outcome(engine, "anthropic", source_id)
    assert account == BOB
    assert tag is not None and tag.set_by == "identity_verification"
    # The admin the organization lists is neither adopted nor even asked for.
    assert not [r for r in seen if r.url.path == "/v1/organizations/me"]
    profile = [r for r in seen if r.url.path == "/api/oauth/profile"]
    assert [r.headers["authorization"] for r in profile] == [f"Bearer {CLAUDE_OAUTH}"]
    assert await cache.get_pending_sources("anthropic") == []


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [401, 403, 404])
async def test_a_claude_token_the_profile_refuses_stays_pending_not_tagged_to_the_org_contact(
    world, status
):
    """A token without the profile scope can't be named: it stays for the operator rather
    than being tagged to whoever the organization lists as its contact."""
    engine, cache = world
    source_id = await _seed(
        world, "anthropic", "env:CLAUDE_CODE_OAUTH_TOKEN", {"oauth_token": CLAUDE_OAUTH}
    )

    await _verify("anthropic", _claude_oauth([], profile_status=status))

    assert _outcome(engine, "anthropic", source_id)[0] == source_id
    assert [s["source_id"] for s in await cache.get_pending_sources("anthropic")] == [source_id]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("account_id", "pinned_pending"),
    [
        ("alice@example.com", False),  # an identified collector, not pinned
        ("alice@example.com", True),  # an identified collector, even on a pending bundle
        ("default", False),  # the server's own default collector, not pinned
    ],
)
async def test_only_the_verifier_looks_a_claude_token_up(world, account_id, pinned_pending):
    from app.services.collectors.anthropic import AnthropicCollector

    engine, cache = world
    source_id = await _seed(
        world, "anthropic", "env:CLAUDE_CODE_OAUTH_TOKEN", {"oauth_token": CLAUDE_OAUTH}
    )
    seen: list[httpx.Request] = []
    collector = AnthropicCollector(account_id=account_id)

    async with httpx.AsyncClient(transport=httpx.MockTransport(_claude_oauth(seen))) as client:
        if pinned_pending:
            async with cache.using_source("anthropic", source_id, source_id):
                await collector._get_claude_oauth(client, CLAUDE_OAUTH)
        else:
            await collector._get_claude_oauth(client, CLAUDE_OAUTH)

    assert not [r for r in seen if r.url.path == "/api/oauth/profile"]
    assert collector.account_id == account_id


@pytest.mark.asyncio
async def test_an_expired_pending_claude_login_is_not_refreshed_into_the_default_account(
    world, monkeypatch
):
    """Refreshing a pinned pending bundle would store the new token with no source metadata and
    publish an unidentified credential as the shared ``default`` account. A sidecar's bundle is
    machine-owned (#445), so the server never refreshes it: this pins that for pending ones."""
    engine, cache = world
    source_id = await _seed(
        world,
        "anthropic",
        "path:/home/u/.claude/.credentials.json",
        {
            "oauth_token": CLAUDE_OAUTH,
            "refresh_token": "pending-rt",  # pragma: allowlist secret
        },
    )
    posts: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "platform.claude.com":
            posts.append(request)
            return httpx.Response(200, json={"access_token": "new", "expires_in": 3600})
        return httpx.Response(401)

    await _verify("anthropic", handler)

    assert posts == []
    assert "default" not in cache._cache.get("anthropic", {})
    assert _outcome(engine, "anthropic", source_id)[0] == source_id


# --- ChatGPT -----------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_pending_chatgpt_cookie_is_verified_through_the_usage_endpoint(world):
    engine, cache = world
    source_id = await _seed(
        world,
        "chatgpt",
        "cookie:chatgpt/session",
        {"cookie___Secure-next-auth.session-token": CHATGPT_COOKIE},
    )
    seen: list[httpx.Request] = []

    await _verify("chatgpt", _chatgpt(seen))

    account, tag = _outcome(engine, "chatgpt", source_id)
    assert account == BOB
    assert tag is not None and tag.set_by == "identity_verification"
    # The exchanged bearer is never published into the shared compatibility cache.
    assert CHATGPT_BEARER not in json.dumps(
        {k: v[0] for k, v in cache._cache.get("chatgpt", {}).items()}
    )


@pytest.mark.asyncio
async def test_a_pinned_chatgpt_source_never_uses_the_servers_own_login(world, monkeypatch):
    """With a server ``CHATGPT_OAUTH_TOKEN``/``auth.json`` present, the pinned cookie bundle
    must still be identified by its own cookie, not the server owner's token."""
    engine, cache = world
    from app.services.credentials.provider import CredentialMap

    # Patch the class, not the shared instance: undoing an instance patch leaves an instance
    # attribute behind that shadows every later class-level patch of this method.
    monkeypatch.setattr(
        "app.services.credentials.provider.CredentialProvider.get_chatgpt_data",
        staticmethod(
            lambda: CredentialMap(
                {"access_token": SERVER_BEARER}, sources={"access_token": "server"}
            )
        ),
    )
    source_id = await _seed(
        world,
        "chatgpt",
        "cookie:chatgpt/session",
        {"cookie___Secure-next-auth.session-token": CHATGPT_COOKIE},
    )
    seen: list[httpx.Request] = []

    await _verify("chatgpt", _chatgpt(seen))

    assert _outcome(engine, "chatgpt", source_id)[0] == BOB
    used = {r.headers.get("authorization") for r in seen}
    assert f"Bearer {SERVER_BEARER}" not in used
    assert f"Bearer {CHATGPT_BEARER}" in used


@pytest.mark.asyncio
async def test_a_chatgpt_bearer_is_not_reused_for_the_next_source(world):
    """Two pending cookies: the second must exchange its own cookie, not reuse the first's
    bearer (the collector instance is shared across attempts)."""
    engine, cache = world
    first = await _seed(
        world,
        "chatgpt",
        "cookie:chatgpt/session",
        {"cookie___Secure-next-auth.session-token": CHATGPT_COOKIE},
    )
    second = await _seed(
        world,
        "chatgpt",
        "env:CHATGPT_SESSION_TOKEN",
        {"session_cookie": "second-cookie"},  # pragma: allowlist secret
    )
    seen: list[httpx.Request] = []
    emails = iter([None, "carol@example.com"])  # first source proves nothing

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path == "/api/auth/session":
            return httpx.Response(200, json={"accessToken": f"bearer-{len(seen)}"})
        email = next(emails)
        body = {k: v for k, v in CHATGPT_USAGE.items() if k != "email"}
        return httpx.Response(200, json={**body, **({"email": email} if email else {})})

    await _verify("chatgpt", handler)

    exchanges = [r for r in seen if r.url.path == "/api/auth/session"]
    assert len(exchanges) == 2, "each source must exchange its own cookie"
    assert CHATGPT_COOKIE in exchanges[0].headers["cookie"]
    assert "second-cookie" in exchanges[1].headers["cookie"]
    usage_auth = [
        r.headers["authorization"] for r in seen if r.url.path == "/backend-api/wham/usage"
    ]
    assert len(set(usage_auth)) == 2, "the second source must not reuse the first one's bearer"
    # The first works but cannot name its account: it stays pending, and the second still got
    # verified instead of being starved.
    assert _outcome(engine, "chatgpt", first)[0] == "default"
    assert _outcome(engine, "chatgpt", second)[0] == "carol@example.com"


@pytest.mark.asyncio
async def test_verification_does_not_overwrite_a_tag_the_operator_set_meanwhile(world):
    """The operator maps a pending source while the verifier is mid-call: theirs wins."""
    engine, cache = world
    origin = "cookie:chatgpt/session"
    source_id = await _seed(
        world, "chatgpt", origin, {"cookie___Secure-next-auth.session-token": CHATGPT_COOKIE}
    )
    with Session(engine) as session:
        CredentialTagRepo.set_tag(
            session,
            provider_id="chatgpt",
            credential_origin=origin,
            account_id="operator-choice@example.com",
            sidecar_id=SIDECAR,
            set_by="operator",
        )
        session.commit()

    manager = CollectorManager()
    key = _verifier(manager, "chatgpt")
    async with httpx.AsyncClient(transport=httpx.MockTransport(_chatgpt([]))) as client:
        cards = await manager._collect_with_source_failover(key, client, {})

    _account, tag = _outcome(engine, "chatgpt", source_id)
    assert tag is not None
    assert (tag.account_id, tag.set_by) == ("operator-choice@example.com", "operator")
    # The contradictory assignment fails closed: nothing is published for the proved
    # account, and the attempt says why.
    assert cards == []
    assert manager.smart_collectors[key].last_collection_reason == (
        "credential source assigned to another account"
    )


@pytest.mark.asyncio
async def test_a_pending_chatgpt_run_does_not_relabel_the_shared_default_slot(world):
    """A configured default account must keep its own label while a sidecar cookie verifies."""
    engine, cache = world
    await cache.store(
        "chatgpt",
        {"oauth_token": "configured-token"},  # pragma: allowlist secret
        account_id="default",
        account_label="Configured Account",
        source="config",
    )
    await _seed(
        world,
        "chatgpt",
        "cookie:chatgpt/session",
        {"cookie___Secure-next-auth.session-token": CHATGPT_COOKIE},
    )

    await _verify("chatgpt", _chatgpt([]))
    await asyncio.sleep(0)  # let any fire-and-forget metadata task run

    assert cache._cache["chatgpt"]["default"][1].get("account_label") == "Configured Account"


@pytest.mark.asyncio
async def test_the_exchanged_bearer_is_never_written_into_a_sidecars_bundle(world):
    """Once a source is identified it is polled by its own collector: the hour-long bearer
    stored into its bundle would shadow the cookie the bundle really holds."""
    engine, cache = world
    source_id = f"sidecar:{SIDECAR}:cookie:chatgpt/session"
    await cache.store(
        "chatgpt",
        {"cookie___Secure-next-auth.session-token": CHATGPT_COOKIE},
        account_id=BOB,
        source_id=source_id,
        source=SIDECAR,
        source_metadata={"sidecar_id": SIDECAR, "identity_pending": False},
    )
    collector = chatgpt.ChatGPTCollector(account_id=BOB)

    async with (
        cache.using_source("chatgpt", BOB, source_id),
        httpx.AsyncClient(transport=httpx.MockTransport(_chatgpt([]))) as client,
    ):
        auth = await collector._get_auth_data(client)

    assert auth["token"] == CHATGPT_BEARER
    bundle = cache._source_cache["chatgpt"][BOB][source_id][0]
    assert "oauth_token" not in bundle


# --- the sidecar ---------------------------------------------------------------------------


def test_a_chatgpt_env_access_token_is_identified_from_its_profile_claim(monkeypatch):
    import base64
    import copy

    from scripts import sidecar

    def b64(d: dict) -> str:
        return base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()

    token = f"{b64({'alg': 'none'})}.{b64({'https://api.openai.com/profile': {'email': BOB}})}.s"
    monkeypatch.setenv("CHATGPT_OAUTH_TOKEN", token)
    config = copy.deepcopy(sidecar.__REGISTRY__["providers"]["chatgpt"])
    config["rules"] = [r for r in config["rules"] if r.get("variable") == "CHATGPT_OAUTH_TOKEN"]
    results, _ = sidecar.GenericCollector.collect_provider("chatgpt", config)
    cards = [c for c in results if c.get("remaining") == "Token"]

    assert cards and cards[0]["account_id"] == BOB
    assert cards[0]["metadata"].get("identity_pending") is not True


@pytest.mark.asyncio
async def test_a_resolved_claude_holder_is_labelled_with_their_email(world):
    """Resolving the holder must not unpin the call, and the card is labelled with the
    holder, not an org admin."""
    from app.services.collectors.anthropic import AnthropicCollector

    _, cache = world
    source_id = await _seed(
        world, "anthropic", "env:CLAUDE_CODE_OAUTH_TOKEN", {"oauth_token": CLAUDE_OAUTH}
    )
    collector = AnthropicCollector(account_id="default")
    seen: list[httpx.Request] = []

    async with httpx.AsyncClient(transport=httpx.MockTransport(_claude_oauth(seen))) as client:
        async with cache.using_source("anthropic", source_id, source_id):
            await collector._get_claude_oauth(client, CLAUDE_OAUTH)

    assert collector.account_id == BOB and collector.account_label == BOB


@pytest.mark.asyncio
async def test_verified_claude_cookie_does_not_publish_disabled_account(world):
    from app.models.db import ProviderConfig

    engine, _cache = world
    await _seed(
        world, "anthropic", "cookie:anthropic/session", {"cookie_sessionKey": CLAUDE_COOKIE}
    )
    with Session(engine) as session:
        session.add(
            ProviderConfig(provider_id="anthropic", account_id=BOB, enabled=False, archived=True)
        )
        session.commit()
    result = await _verify("anthropic", _claude_web())
    assert result == []
    with Session(engine) as session:
        config = session.exec(select(ProviderConfig)).one()
        assert config.enabled is False
        assert config.archived is True


@pytest.mark.asyncio
async def test_saved_org_change_after_claude_verification_discards_old_org_cards(world):
    from app.models.db import ProviderConfig

    engine, _cache = world
    await _seed(
        world, "anthropic", "cookie:anthropic/session", {"cookie_sessionKey": CLAUDE_COOKIE}
    )
    org_a = "11111111-1111-4111-8111-111111111111"
    org_b = "22222222-2222-4222-8222-222222222222"

    with Session(engine) as session:
        session.add(
            ProviderConfig(provider_id="anthropic", account_id=BOB, claude_organization_id=org_a)
        )
        session.commit()
    manager = CollectorManager()
    key = _verifier(manager, "anthropic")
    smart = manager.smart_collectors[key]
    collect = smart.collect

    async def interleaved(client):
        result = await collect(client)

        def _switch_org() -> None:
            with Session(engine) as session:
                config = session.exec(select(ProviderConfig)).one()
                config.claude_organization_id = org_b
                session.add(config)
                session.commit()

        await asyncio.to_thread(_switch_org)
        return result

    smart.collect = interleaved
    async with httpx.AsyncClient(transport=httpx.MockTransport(_claude_web())) as client:
        result = await manager._collect_with_source_failover(key, client, {})
    assert result == []


@pytest.mark.asyncio
async def test_reconciliation_does_not_promote_new_pending_generation_using_old_automatic_tag(
    world,
):
    _engine, cache = world
    source_id = await _seed(
        world, "anthropic", "cookie:anthropic/session", {"cookie_sessionKey": CLAUDE_COOKIE}
    )
    await _verify("anthropic", _claude_web())
    await cache.store(
        "anthropic",
        {"cookie_sessionKey": "replacement-cookie"},
        account_id=source_id,
        source_id=source_id,
        source=SIDECAR,
        source_metadata={
            "identity_pending": True,
            "credential_origin": "cookie:anthropic/session",
            "sidecar_id": SIDECAR,
            "source_type": "cookie",
        },
    )
    await CollectorManager().reconcile_token_cache_from_durable_tags()
    pending = await cache.get_pending_sources("anthropic")
    assert len(pending) == 1
    assert pending[0]["tokens"]["cookie_sessionKey"] == "replacement-cookie"


@pytest.mark.asyncio
async def test_claude_pending_sources_survive_real_manager_poller_and_resync(
    world, monkeypatch, caplog
):
    from app.models.db import LatestUsage
    from app.services.poller import BackgroundPoller

    engine, cache = world
    # Verifier worker exceptions are deliberately DEBUG-only before identity is
    # known. Capture them so a lifecycle failure retains the actual cause.
    caplog.set_level("DEBUG", logger="app.services.collector_manager")
    monkeypatch.setattr("app.services.token_cache.token_cache", cache)
    await _seed(
        world,
        "anthropic",
        "cookie:anthropic/chrome/Default/store#aaaaaaaaaaaa",
        {"cookie_sessionKey": CLAUDE_COOKIE},
    )
    await _seed(
        world,
        "anthropic_console",
        "cookie:anthropic_console/chrome/Default/store#bbbbbbbbbbbb",
        {"session_cookie": "console-cookie"},
    )
    manager = CollectorManager()
    manager.collector_registry = {
        p: spec
        for p, spec in manager.collector_registry.items()
        if p in ("anthropic", "anthropic_console")
    }
    org = "11111111-1111-4111-8111-111111111111"

    def upstream(request):
        if request.url.path == "/api/account":
            return httpx.Response(200, json={"email_address": BOB})
        if request.url.path == "/api/organizations":
            return httpx.Response(200, json=[{"uuid": org, "name": "Org", "capabilities": ["api"]}])
        if request.url.path.endswith("/prepaid/credits"):
            return httpx.Response(200, json={"amount": 1234, "currency": "USD"})
        return httpx.Response(200, json=CLAUDE_USAGE)

    monkeypatch.setattr("app.services.poller.manager", manager)
    monkeypatch.setattr("app.services.poller.engine", engine)
    manager._client = httpx.AsyncClient(
        transport=httpx.MockTransport(upstream), event_hooks={"response": [cache.observe_response]}
    )
    try:
        await manager.sync_collectors(force=True)
        assert len(manager.smart_collectors) == 4
        poller = BackgroundPoller()
        await poller.poll_now()
        await manager.sync_collectors(force=True)
        assert len(await cache.get_all_active_accounts()) == 2
        assert f"anthropic:{BOB}" in manager.smart_collectors
        assert f"anthropic_console:{org}" in manager.smart_collectors
        await poller.poll_now()
        await manager.sync_collectors(force=True)
        assert len(await cache.get_all_active_accounts()) == 2
        with Session(engine) as session:
            rows = session.exec(select(LatestUsage)).all()
            assert {row.provider_id for row in rows} == {"anthropic", "anthropic_console"}
            for row in rows:
                card = json.loads(row.card_json)
                assert not card.get("error_type")
                assert card["data_source"] == "web"
                assert card["input_source"] == "sidecar"
    finally:
        await manager.close()


@pytest.mark.asyncio
async def test_a_sidecar_source_without_origin_metadata_still_publishes(world):
    """Legacy sidecar bundles carry no ``credential_origin``: they skip identity promotion
    and the operator-assignment guard entirely and keep publishing as before."""
    _engine, cache = world
    await cache.store(
        "chatgpt",
        {"cookie___Secure-next-auth.session-token": CHATGPT_COOKIE},
        account_id="default",
        source_id=f"sidecar:{SIDECAR}:legacy",
        source=SIDECAR,
        source_metadata={"source_type": "cookie", "sidecar_id": SIDECAR},
    )
    manager = CollectorManager()
    cls, name, ttl = manager.collector_registry["chatgpt"]
    key = "chatgpt:default"
    manager.smart_collectors[key] = SmartCollector(
        collector=cls(account_id="default"), collector_name=name, ttl=ttl
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(_chatgpt([]))) as client:
        cards = await manager._collect_with_source_failover(key, client, {})

    assert cards and not any(card.get("error_type") for card in cards)
    assert manager.smart_collectors[key].last_collection_reason != (
        "credential source assigned to another account"
    )
