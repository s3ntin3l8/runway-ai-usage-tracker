"""A claude.ai session in the server's environment becomes a proven account (#724)."""

from __future__ import annotations

import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import SQLModel, create_engine, select
from sqlmodel.orm.session import Session

from app.models.db import CredentialSource, ProviderConfig
from app.services import claude_server_sources
from app.services.claude_server_sources import ENV_VARIABLE, env_source_id, sync_env_source
from app.services.token_cache import token_cache

COOKIE = "sk-ant-sid01-env-sample"  # pragma: allowlist secret
ORG = "22222222-2222-4222-8222-222222222222"


class _Manager:
    def __init__(self) -> None:
        self.forced: list[bool] = []

    async def sync_collectors(self, *, force: bool = False) -> None:
        self.forced.append(force)


@pytest.fixture
def engine(monkeypatch):
    # The suite-wide ``mock_db_session`` fixture replaces ``sqlmodel.Session``; this test
    # needs a real in-memory database.
    monkeypatch.setattr("sqlmodel.Session", Session)
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    monkeypatch.setattr("app.core.db.engine", engine)
    return engine


@pytest.fixture(autouse=True)
def _fresh_state():
    claude_server_sources.reset_state()
    yield
    claude_server_sources.reset_state()


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv(ENV_VARIABLE, COOKIE)


@pytest.fixture
def proves_person(claude_proof):
    claude_proof.identity = "person@example.com"
    claude_proof.organization_id = ORG
    claude_proof.account_label = "person@example.com"
    claude_proof.billing_type = "subscription"
    return claude_proof


async def _sync(manager: _Manager) -> None:
    await sync_env_source(manager)
    task = claude_server_sources._state.task
    if task is not None:
        await task


def _rows(engine, model):
    with Session(engine) as session:
        return list(session.exec(select(model)).all())


async def test_the_session_becomes_the_account_claude_proves(engine, env, proves_person):
    manager = _Manager()

    await _sync(manager)

    [config] = _rows(engine, ProviderConfig)
    assert (config.provider_id, config.account_id) == ("anthropic", "person@example.com")
    assert config.claude_organization_id == ORG
    assert (config.billing_type, config.billing_type_source) == ("subscription", "detected")
    [source] = _rows(engine, CredentialSource)
    assert (source.account_id, source.source_id) == ("person@example.com", env_source_id())
    cached = await token_cache.get("anthropic", "person@example.com")
    assert cached is not None and cached["cookie_sessionKey"] == COOKIE
    assert manager.forced == [True]
    assert proves_person.calls == [{"cookie": COOKIE, "oauth_token": None}]


async def test_a_proven_session_is_cached_again_without_asking_claude(engine, env, proves_person):
    manager = _Manager()
    await _sync(manager)
    await token_cache.reset()

    await _sync(manager)

    assert len(proves_person.calls) == 1
    cached = await token_cache.get("anthropic", "person@example.com")
    assert cached is not None and cached["cookie_sessionKey"] == COOKIE


async def test_a_refused_session_is_shown_and_retried_only_after_a_rest(
    engine, env, claude_proof, monkeypatch
):
    claude_proof.error = ("Claude rejected this credential", 422)
    now = [1000.0]
    monkeypatch.setattr(claude_server_sources.time, "monotonic", lambda: now[0])
    manager = _Manager()

    await _sync(manager)
    await _sync(manager)

    assert _rows(engine, ProviderConfig) == []
    [source] = _rows(engine, CredentialSource)
    assert (source.account_id, source.health) == ("default", "auth_failed")
    assert len(claude_proof.calls) == 1
    assert manager.forced == []

    now[0] += claude_server_sources.RETRY_BASE_SECONDS + 1
    claude_proof.error = None
    claude_proof.identity = "person@example.com"
    await _sync(manager)

    assert len(claude_proof.calls) == 2
    [source] = _rows(engine, CredentialSource)
    assert source.account_id == "person@example.com"  # the failure row followed the account


async def test_an_unreachable_claude_reads_unavailable(engine, env, claude_proof):
    await _sync(_Manager())

    [source] = _rows(engine, CredentialSource)
    assert source.health == "unavailable"


async def test_no_environment_session_asks_nothing(engine, claude_proof, monkeypatch):
    monkeypatch.delenv(ENV_VARIABLE, raising=False)

    await _sync(_Manager())

    assert claude_proof.calls == []
    assert _rows(engine, CredentialSource) == []


async def test_a_disabled_account_does_not_take_the_session_and_says_why(
    engine, env, proves_person
):
    with Session(engine) as session:
        session.add(
            ProviderConfig(provider_id="anthropic", account_id="person@example.com", enabled=False)
        )
        session.commit()
    manager = _Manager()

    await _sync(manager)

    assert await token_cache.get("anthropic", "person@example.com") is None
    assert manager.forced == []
    [source] = _rows(engine, CredentialSource)
    assert (source.account_id, source.health) == ("default", "unavailable")
    assert "does not accept this session" in source.last_error


async def test_a_merge_of_the_proven_account_is_followed_not_undone(engine, env, proves_person):
    """The merge moves the rows and evicts the retired id; the next sync must not put the
    bundle back under it."""
    manager = _Manager()
    await _sync(manager)
    with Session(engine) as session:
        for model in (ProviderConfig, CredentialSource):
            for row in session.exec(select(model)).all():
                row.account_id = "other@example.com"
                session.add(row)
        session.commit()
    await token_cache.remove("anthropic", "person@example.com")

    await _sync(manager)

    assert await token_cache.get("anthropic", "person@example.com") is None
    cached = await token_cache.get("anthropic", "other@example.com")
    assert cached is not None and cached["cookie_sessionKey"] == COOKIE
    assert len(proves_person.calls) == 1


async def test_a_merged_away_account_never_gets_the_session_back(
    engine, env, proves_person, monkeypatch
):
    manager = _Manager()
    await _sync(manager)
    await token_cache.remove("anthropic", "person@example.com")
    monkeypatch.setattr(
        "app.services.account_merges.is_merged_away",
        lambda session, provider_id, account_id: "other@example.com",
    )

    await _sync(manager)

    assert await token_cache.get("anthropic", "person@example.com") is None
    assert len(proves_person.calls) == 1


@pytest.mark.parametrize("trigger", ["restart", "forgotten_row"])
async def test_a_reproven_merged_away_identity_follows_the_merge(
    engine, env, proves_person, trigger
):
    """A restart (or a lost source row) proves the session again: the identity Claude
    names was merged away, so it must not get a new account back."""
    from app.services.account_merges import record_account_merge

    manager = _Manager()
    await _sync(manager)
    with Session(engine) as session:
        record_account_merge(session, "anthropic", "person@example.com", "other@example.com")
        for model in (ProviderConfig, CredentialSource):
            for row in session.exec(select(model)).all():
                if trigger == "forgotten_row" and model is CredentialSource:
                    session.delete(row)
                else:
                    row.account_id = "other@example.com"
                    session.add(row)
        session.commit()
    await token_cache.remove("anthropic", "person@example.com")
    if trigger == "restart":
        claude_server_sources.reset_state()

    await _sync(manager)

    assert len(proves_person.calls) == 2
    assert [c.account_id for c in _rows(engine, ProviderConfig)] == ["other@example.com"]
    assert [s.account_id for s in _rows(engine, CredentialSource)] == ["other@example.com"]
    assert await token_cache.get("anthropic", "person@example.com") is None
    cached = await token_cache.get("anthropic", "other@example.com")
    assert cached is not None and cached["cookie_sessionKey"] == COOKIE


async def test_a_refusal_names_the_account_the_merge_went_into(engine, env, proves_person):
    from app.services.account_merges import record_account_merge

    with Session(engine) as session:
        record_account_merge(session, "anthropic", "person@example.com", "other@example.com")
        session.add(
            ProviderConfig(provider_id="anthropic", account_id="other@example.com", enabled=False)
        )
        session.commit()

    await _sync(_Manager())

    [source] = _rows(engine, CredentialSource)
    assert source.last_error.startswith("other@example.com does not accept this session")


async def test_a_forgotten_session_is_proven_again(engine, env, proves_person):
    manager = _Manager()
    await _sync(manager)
    with Session(engine) as session:
        for row in session.exec(select(CredentialSource)).all():
            session.delete(row)
        session.commit()

    await _sync(manager)

    assert len(proves_person.calls) == 2
    [source] = _rows(engine, CredentialSource)
    assert source.account_id == "person@example.com"


async def test_the_session_joins_an_account_a_sidecar_already_feeds(engine, env, proves_person):
    with Session(engine) as session:
        session.add(ProviderConfig(provider_id="anthropic", account_id="person@example.com"))
        session.add(
            CredentialSource(
                provider_id="anthropic",
                account_id="person@example.com",
                source_id="sidecar:mac:cookie",
                source_type="cookie",
                source_label="Chrome",
                sidecar_id="mac",
                credential_origin="cookie:anthropic/chrome",
            )
        )
        session.commit()

    await _sync(_Manager())

    assert len(_rows(engine, ProviderConfig)) == 1
    sources = {(s.account_id, s.source_id) for s in _rows(engine, CredentialSource)}
    assert sources == {
        ("person@example.com", "sidecar:mac:cookie"),
        ("person@example.com", env_source_id()),
    }
    # The environment session follows the sidecar's, not ahead of it.
    by_id = {s.source_id: s.priority for s in _rows(engine, CredentialSource)}
    assert by_id[env_source_id()] > by_id["sidecar:mac:cookie"]


async def test_the_collectors_pick_up_the_proven_account(engine, env, proves_person):
    """Through the real manager: the sync starts the proof, the proof re-syncs."""
    from app.services.collector_manager import CollectorManager

    manager = CollectorManager()
    manager.smart_collectors = {}

    await manager.sync_collectors(force=True)
    task = claude_server_sources._state.task
    assert task is not None
    await task

    assert "anthropic:person@example.com" in manager.smart_collectors
