"""`/system/credentials` — the inventory plus per-source refresh and removal."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.core.db import get_session
from app.main import app
from app.models.db import AuditLog, CredentialSource
from app.services.credentials import inventory as credential_inventory
from app.services.token_cache import TokenCache
from tests.fixtures.test_client import TestClient

ALICE = "alice@example.com"


def _audit(session: Session) -> list[AuditLog]:
    return list(session.exec(select(AuditLog).order_by(AuditLog.ts)).all())


@pytest.fixture(name="session")
def session_fixture():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as s:
        yield s


@pytest.fixture(name="cache")
def cache_fixture(monkeypatch) -> TokenCache:
    fresh = TokenCache()
    monkeypatch.setattr("app.api.endpoints.system_credentials.token_cache", fresh)
    monkeypatch.setattr(credential_inventory, "token_cache", fresh)
    return fresh


@pytest.fixture(name="client")
def client_fixture(session: Session, cache, monkeypatch):
    monkeypatch.setattr(credential_inventory, "engine", session.get_bind())
    monkeypatch.setattr(credential_inventory, "scan_server_credentials", lambda: ({}, set()))
    app.dependency_overrides[get_session] = lambda: session
    yield TestClient(app)
    app.dependency_overrides.clear()


def _headers() -> dict[str, str]:
    from app.core.config import settings

    return {"X-Admin-Key": settings.ADMIN_API_KEY} if settings.ADMIN_API_KEY else {}


def _add(session: Session, **kw) -> None:
    session.add(
        CredentialSource(
            **{
                "provider_id": "gemini",
                "account_id": ALICE,
                "source_id": "sidecar:a",
                "source_type": "file",
                "source_label": "oauth_creds.json",
                "credential_origin": "path:/x/oauth_creds.json",
                "sidecar_id": "host-a",
                **kw,
            }
        )
    )
    session.commit()


def test_get_inventory_returns_typed_payload(client, session):
    _add(session)
    resp = client.get("/api/v1/system/credentials", headers=_headers())
    assert resp.status_code == 200, resp.text
    body = resp.json()
    (provider,) = body["providers"]
    assert provider["provider_id"] == "gemini"
    (account,) = provider["accounts"]
    (source,) = account["sources"]
    assert source["source_id"] == "sidecar:a" and source["origin_kind"] == "machine"
    assert set(body) >= {"machines", "unmapped_count", "rule_count", "pending_usage_events"}


@pytest.mark.asyncio
async def test_refresh_writes_back_into_the_source_bundle(client, session, cache):
    _add(session)
    await cache.store(
        "gemini",
        {"oauth_token": "old", "refresh_token": "rt1"},
        account_id=ALICE,
        source_id="sidecar:a",
    )
    refreshed = AsyncMock(return_value={"oauth_token": "new", "refresh_token": "rt2"})
    with patch("app.services.token_refresher.refresh_oauth_token", new=refreshed):
        resp = client.post(
            f"/api/v1/system/credentials/gemini/{ALICE}/sidecar:a/refresh", headers=_headers()
        )

    assert resp.status_code == 200, resp.text
    (bundle,) = await cache.get_source_candidates("gemini", ALICE)
    assert bundle["tokens"]["oauth_token"] == "new"
    assert bundle["tokens"]["refresh_token"] == "rt2"
    (row,) = _audit(session)
    assert row.action == "credential.source_refresh"
    assert row.target_id == f"gemini/{ALICE}"
    assert json.loads(row.payload_json) == {"source_id": "sidecar:a"}
    assert "rt2" not in (row.payload_json or "")


@pytest.mark.asyncio
async def test_refresh_unknown_source_404_and_no_refresh_token_400(client, session, cache):
    unknown = client.post(
        f"/api/v1/system/credentials/gemini/{ALICE}/sidecar:nope/refresh", headers=_headers()
    )
    assert unknown.status_code == 404

    await cache.store("gemini", {"oauth_token": "only"}, account_id=ALICE, source_id="sidecar:a")
    no_rt = client.post(
        f"/api/v1/system/credentials/gemini/{ALICE}/sidecar:a/refresh", headers=_headers()
    )
    assert no_rt.status_code == 400
    assert _audit(session) == []  # failed refreshes are not audited


@pytest.mark.asyncio
async def test_delete_removes_bundle_and_durable_row_for_machine_source(client, session, cache):
    _add(session)
    _add(session, source_id="sidecar:b", sidecar_id="host-b")
    await cache.store("gemini", {"oauth_token": "tok"}, account_id=ALICE, source_id="sidecar:a")

    resp = client.delete(f"/api/v1/system/credentials/gemini/{ALICE}/sidecar:a", headers=_headers())

    assert resp.status_code == 200, resp.text
    assert await cache.get_source_candidates("gemini", ALICE) == []
    remaining = {r.source_id for r in session.exec(select(CredentialSource)).all()}
    assert remaining == {"sidecar:b"}  # the other machine's credential is untouched
    (row,) = _audit(session)
    assert row.action == "credential.source_delete"
    assert row.target_id == f"gemini/{ALICE}"
    assert json.loads(row.payload_json) == {"source_id": "sidecar:a"}


def test_delete_refuses_config_and_server_sources(client, session):
    _add(session, source_id="config:gemini:alice", sidecar_id=None, source_type="config")
    _add(session, source_id="server:gemini:env:KEY", sidecar_id=None, source_type="env")
    for source_id in ("config:gemini:alice", "server:gemini:env:KEY"):
        resp = client.delete(
            f"/api/v1/system/credentials/gemini/{ALICE}/{source_id}", headers=_headers()
        )
        assert resp.status_code == 409
        assert "Settings" in resp.json()["detail"]
    assert len(session.exec(select(CredentialSource)).all()) == 2


def test_delete_unknown_source_is_404(client):
    resp = client.delete(
        f"/api/v1/system/credentials/gemini/{ALICE}/sidecar:nope", headers=_headers()
    )
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_delete_refuses_a_live_config_bundle_even_without_a_durable_row(client, cache):
    await cache.store(
        "gemini",
        {"api_key": "pasted"},  # pragma: allowlist secret
        account_id=ALICE,
        source_id="config:gemini:alice",
    )
    resp = client.delete(
        f"/api/v1/system/credentials/gemini/{ALICE}/config:gemini:alice", headers=_headers()
    )
    assert resp.status_code == 409
    assert len(await cache.get_source_candidates("gemini", ALICE)) == 1


def _server_origin(exp=None, **kw):
    return {
        "source_type": "file",
        "label": "oauth_creds.json",
        "keys": ["oauth_token"],
        "managed": False,
        "shadowed": False,
        "exp": exp,
        "rollable": False,
        **kw,
    }


def _inventory_server_row(client):
    body = client.get("/api/v1/system/credentials", headers=_headers()).json()
    (row,) = [
        s
        for p in body["providers"]
        for a in p["accounts"]
        for s in a["sources"]
        if s["origin_kind"] == "server"
    ]
    return row


def test_a_registered_server_row_keeps_a_durable_rejection_when_its_credential_is_replaced(
    client, session, monkeypatch
):
    """The row was rejected and its stored expiry has passed; the host has since swapped in
    a fresh credential. The rejection (recorded at the last collection) must still show."""
    import time

    _add(
        session,
        provider_id="gemini",
        account_id="default",
        source_id="server:gemini:file:oauth_creds.json",
        source_type="file",
        source_label="oauth_creds.json",
        credential_origin=None,
        sidecar_id=None,
        health="auth_failed",
        credential_expires_at=datetime.now(UTC) - timedelta(days=1),
        token_types_json='["oauth_token"]',
    )
    origin = _server_origin(exp=time.time() + 3600)
    monkeypatch.setattr(
        credential_inventory,
        "scan_server_credentials",
        lambda: ({"gemini": [origin]}, {"gemini"}),
    )

    row = _inventory_server_row(client)

    assert row["status"] == "invalid"
    assert row["expires_in_seconds"] > 0, "the expiry shown is the host's current credential"


def test_a_registered_server_row_drops_a_stale_expiry_the_scan_no_longer_sees(
    client, session, monkeypatch
):
    _add(
        session,
        provider_id="zai",
        account_id="default",
        source_id="server:zai:env:ZAI_API_KEY",
        source_type="env",
        source_label="ZAI_API_KEY",
        credential_origin=None,
        sidecar_id=None,
        credential_expires_at=datetime.now(UTC) - timedelta(days=1),
        token_types_json='["api_key"]',
    )
    origin = _server_origin(source_type="env", label="ZAI_API_KEY", keys=["api_key"], exp=None)
    monkeypatch.setattr(
        credential_inventory, "scan_server_credentials", lambda: ({"zai": [origin]}, {"zai"})
    )

    row = _inventory_server_row(client)

    assert row["status"] == "valid"
    assert row["expires_at"] is None


@pytest.mark.asyncio
async def test_forgetting_the_last_source_clears_the_accounts_rejection_flag(
    client, session, cache
):
    from app.services import auth_failures

    auth_failures.reset()
    _add(session)
    _add(session, source_id="sidecar:b", sidecar_id="host-b")
    await cache.store("gemini", {"oauth_token": "t"}, account_id=ALICE, source_id="sidecar:a")
    auth_failures.mark("gemini", ALICE)

    client.delete(f"/api/v1/system/credentials/gemini/{ALICE}/sidecar:a", headers=_headers())
    assert auth_failures.flagged_accounts("gemini") == {ALICE}, "another source still stands"

    client.delete(f"/api/v1/system/credentials/gemini/{ALICE}/sidecar:b", headers=_headers())
    assert auth_failures.flagged_accounts("gemini") == set()


def test_inventory_warns_about_unmapped_credentials_that_stop_collection(client, session):
    from app.models.db import PendingCredentialTag
    from app.services.credentials.tags import CredentialTagRepo

    for origin in ("env:A_KEY", "env:B_KEY"):
        session.add(
            PendingCredentialTag(
                sidecar_id="host-a",
                provider_id="deepseek",
                credential_origin=origin,
                reason="token_withheld",
            )
        )
    session.commit()

    body = client.get("/api/v1/system/credentials", headers=_headers()).json()
    assert body["unmapped_count"] == 2
    assert {b["credential_origin"] for b in body["blocked_collection"]} == {
        "env:A_KEY",
        "env:B_KEY",
    }
    assert all(
        b["sidecar_id"] == "host-a" and b["provider_id"] == "deepseek"
        for b in body["blocked_collection"]
    )

    # Once an operator tags one, it is no longer waiting: the count and the warning drop it,
    # exactly as the Untagged list does.
    CredentialTagRepo.set_tag(
        session,
        provider_id="deepseek",
        credential_origin="env:A_KEY",
        account_id="alice@example.com",
        sidecar_id="host-a",
    )
    session.commit()
    body = client.get("/api/v1/system/credentials", headers=_headers()).json()
    assert body["unmapped_count"] == 1
    assert [b["credential_origin"] for b in body["blocked_collection"]] == ["env:B_KEY"]


@pytest.mark.asyncio
async def test_bulk_remove_forgets_machine_sources_and_skips_managed_ones(client, session, cache):
    for sid, host in (("sidecar:a", "host-a"), ("sidecar:b", "host-b"), ("sidecar:c", "host-c")):
        _add(session, source_id=sid, sidecar_id=host)
    _add(session, source_id="config:gemini:alice", sidecar_id=None, source_type="config")
    await cache.store("gemini", {"oauth_token": "tok"}, account_id=ALICE, source_id="sidecar:a")

    resp = client.post(
        f"/api/v1/system/credentials/gemini/{ALICE}/remove",
        json={"source_ids": ["sidecar:a", "sidecar:b", "config:gemini:alice", "sidecar:nope"]},
        headers=_headers(),
    )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["removed"] == ["sidecar:a", "sidecar:b"]
    assert body["skipped"] == [
        {"source_id": "config:gemini:alice", "reason": "managed_elsewhere"},
        {"source_id": "sidecar:nope", "reason": "not_found"},
    ]
    assert {r.source_id for r in session.exec(select(CredentialSource)).all()} == {
        "sidecar:c",
        "config:gemini:alice",
    }
    assert await cache.get_source_candidates("gemini", ALICE) == []
    (row,) = _audit(session)
    assert row.action == "credential.sources_remove"
    assert row.target_id == f"gemini/{ALICE}"
    assert json.loads(row.payload_json) == {"removed": body["removed"], "skipped": body["skipped"]}


@pytest.mark.asyncio
async def test_bulk_remove_that_removes_nothing_writes_no_audit_row(client, session, cache):
    resp = client.post(
        f"/api/v1/system/credentials/gemini/{ALICE}/remove",
        json={"source_ids": ["sidecar:nope"]},
        headers=_headers(),
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["removed"] == []
    assert _audit(session) == []


@pytest.mark.asyncio
async def test_bulk_remove_keeps_the_active_login_that_a_dead_copy_shares(client, session, cache):
    _add(session, source_id="sidecar:live", sidecar_id="host-a")
    _add(session, source_id="sidecar:dead", sidecar_id="host-b")
    shared = {
        "oauth_token": "same-access",
        "refresh_token": "same-refresh",
    }  # pragma: allowlist secret
    await cache.store("gemini", dict(shared), account_id=ALICE, source_id="sidecar:live")
    await cache.store("gemini", dict(shared), account_id=ALICE, source_id="sidecar:dead")

    resp = client.post(
        f"/api/v1/system/credentials/gemini/{ALICE}/remove",
        json={"source_ids": ["sidecar:dead"]},
        headers=_headers(),
    )

    assert resp.json()["removed"] == ["sidecar:dead"]
    assert (await cache.get("gemini", ALICE))["oauth_token"] == "same-access"
    assert [c["source_id"] for c in await cache.get_source_candidates("gemini", ALICE)] == [
        "sidecar:live"
    ]


def test_bulk_remove_rejects_an_empty_or_oversized_batch(client):
    url = f"/api/v1/system/credentials/gemini/{ALICE}/remove"
    assert client.post(url, json={"source_ids": []}, headers=_headers()).status_code == 422
    too_many = {"source_ids": [f"sidecar:{i}" for i in range(51)]}
    assert client.post(url, json=too_many, headers=_headers()).status_code == 422


def test_bulk_remove_that_removes_nothing_leaves_the_rejection_flag_alone(client):
    from app.services import auth_failures

    auth_failures.reset()
    auth_failures.mark("gemini", ALICE)

    resp = client.post(
        f"/api/v1/system/credentials/gemini/{ALICE}/remove",
        json={"source_ids": ["server:gemini:env:KEY", "sidecar:nope"]},
        headers=_headers(),
    )

    assert resp.json()["removed"] == []
    assert ALICE in auth_failures.flagged_accounts("gemini")
    auth_failures.reset()


def test_migration_notice_read_and_persisted_dismissal(client, session):
    from app.services.credentials.sources import (
        prune_unmanaged_server_file_sources,
        register_server_source,
    )

    assert (
        client.get("/api/v1/system/credentials", headers=_headers()).json()[
            "credential_file_migration_notice"
        ]
        is None
    )
    register_server_source(
        session,
        provider_id="gemini",
        account_id="default",
        source_type="file",
        label="oauth_creds.json",
    )
    session.commit()
    prune_unmanaged_server_file_sources(session)
    session.commit()
    notice = client.get("/api/v1/system/credentials", headers=_headers()).json()[
        "credential_file_migration_notice"
    ]
    assert notice["providers"] == [{"provider_id": "gemini", "name": "Gemini API"}]
    assert notice["removed_count"] == 1
    for _ in range(2):
        response = client.post(
            "/api/v1/system/credentials/migration-notice/dismiss", headers=_headers()
        )
        assert response.status_code == 200
    assert (
        client.get("/api/v1/system/credentials", headers=_headers()).json()[
            "credential_file_migration_notice"
        ]
        is None
    )


def test_migration_dismiss_requires_admin(client, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "ADMIN_API_KEY", "test-admin")  # pragma: allowlist secret
    response = client.post("/api/v1/system/credentials/migration-notice/dismiss")
    assert response.status_code in (401, 403)


def test_inventory_stops_warning_when_a_credential_is_parked_on_an_archived_account(
    client, session
):
    """A retired provider's credential can be parked on its archived account.

    The warning and the count follow the same definition as the Untagged
    list: a parked mapping resolves the origin, so the operator is not nagged
    about a credential they already dealt with.
    """
    from app.models.db import PendingCredentialTag, ProviderConfig
    from app.services.credentials.tags import CredentialTagRepo

    session.add(
        PendingCredentialTag(
            sidecar_id="host-a",
            provider_id="kimi_coding",
            credential_origin="path:/home/u/.kimi/credentials.json",
            reason="token_withheld",
        )
    )
    session.add(
        ProviderConfig(
            provider_id="kimi_coding",
            account_id="retired@example.com",
            enabled=False,
            archived=True,
        )
    )
    session.commit()

    body = client.get("/api/v1/system/credentials", headers=_headers()).json()
    assert body["unmapped_count"] == 1
    assert [b["credential_origin"] for b in body["blocked_collection"]] == [
        "path:/home/u/.kimi/credentials.json"
    ]

    CredentialTagRepo.set_tag(
        session,
        provider_id="kimi_coding",
        credential_origin="path:/home/u/.kimi/credentials.json",
        account_id="retired@example.com",
        sidecar_id="host-a",
    )
    session.commit()

    body = client.get("/api/v1/system/credentials", headers=_headers()).json()
    assert body["unmapped_count"] == 0
    assert body["blocked_collection"] == []


@pytest.mark.parametrize(
    ("config", "enabled", "archived"),
    [
        (None, True, False),
        ({"enabled": True}, True, False),
        ({"enabled": False}, False, False),
        ({"enabled": False, "archived": True}, False, True),
        ({"enabled": True, "archived": True}, False, True),
    ],
)
def test_inventory_says_whether_an_account_is_collecting(
    client, session, config, enabled, archived
):
    """A machine-sourced dead credential carries its account's state, so the client can
    leave it out of the attention banner while still listing it."""
    from app.models.db import ProviderConfig

    _add(
        session,
        provider_id="kimi_coding",
        credential_expires_at=datetime.now(UTC) - timedelta(hours=1),
    )
    if config is not None:
        # The operator's spelling: it matches the stored account only once canonicalised.
        session.add(ProviderConfig(provider_id="kimi_coding", account_id=ALICE.upper(), **config))
        session.commit()

    body = client.get("/api/v1/system/credentials", headers=_headers()).json()

    (provider,) = body["providers"]
    (account,) = provider["accounts"]
    assert (account["enabled"], account["archived"]) == (enabled, archived)
    (source,) = account["sources"]
    assert source["status"] == "expired"


def test_inventory_marks_a_failure_a_working_sibling_superseded(client, session):
    """A cookie saved in Settings failed at T; failover has used the account's machine login
    since, so the cookie was never retried. Its failure is an old verdict: ``superseded``."""
    from app.models.db import ProviderConfig

    email = "alice@example.com"
    attempted = datetime.now(UTC) - timedelta(hours=2)
    session.add(ProviderConfig(provider_id="anthropic", account_id=email, enabled=True))
    session.add(
        CredentialSource(
            provider_id="anthropic",
            account_id=email,
            source_id=f"config:anthropic:{email}",
            source_type="config",
            source_label="Settings",
            health="unavailable",
            last_error="Collection failed",
            last_attempt_at=attempted,
        )
    )
    sibling = CredentialSource(
        provider_id="anthropic",
        account_id=email,
        source_id="sidecar:keychain",
        source_type="keychain",
        source_label="Claude Code",
        credential_origin="keychain:Claude Code-credentials",
        sidecar_id="host-a",
        # An OAuth login: failover tries it before the cookie-only Settings source.
        token_types_json='["oauth_token"]',
        health="healthy",
        last_success_at=attempted + timedelta(hours=1),
    )
    session.add(sibling)
    session.commit()

    def config_source() -> dict:
        body = client.get("/api/v1/system/credentials", headers=_headers()).json()
        (provider,) = [p for p in body["providers"] if p["provider_id"] == "anthropic"]
        sources = [s for a in provider["accounts"] for s in a["sources"]]
        (source,) = [s for s in sources if s["source_id"].startswith("config:")]
        return source

    source = config_source()
    assert source["superseded"] is True
    # The raw verdict stays in the payload; only the flag says how to read it.
    assert source["health"] == "unavailable"
    assert source["last_error"] == "Collection failed"
    assert source["last_attempt_at"] is not None

    # A sibling success from before the failed attempt says nothing about it.
    sibling.last_success_at = attempted - timedelta(hours=1)
    session.add(sibling)
    session.commit()
    assert config_source()["superseded"] is False

    # A cookie-only sibling ranks behind the config source (same priority, later id), so the
    # config source is retried every cycle: its failure is current, whatever succeeds after.
    sibling.last_success_at = attempted + timedelta(hours=1)
    sibling.token_types_json = '["session_cookie"]'
    session.add(sibling)
    session.commit()
    assert config_source()["superseded"] is False


@pytest.mark.asyncio
async def test_superseded_ranks_a_sibling_by_its_live_bundle_not_its_stored_row(
    client, session, cache
):
    """Prod, 2026-11-30: the working keychain login's row recorded no token types (``[]``)
    while its live bundle holds an OAuth token. Failover ranks the bundle, so it tries the
    login before the cookie-only Settings source; the stored row alone would rank it behind
    (``config:`` sorts before ``sidecar:``) and leave the cookie's old failure looking current.
    """
    from app.models.db import ProviderConfig

    email = "alice@example.com"
    attempted = datetime.now(UTC) - timedelta(days=1)
    session.add(ProviderConfig(provider_id="anthropic", account_id=email, enabled=True))
    session.add(
        CredentialSource(
            provider_id="anthropic",
            account_id=email,
            source_id=f"config:anthropic:{email}",
            source_type="config",
            source_label="Settings",
            health="unavailable",
            last_error="Collection failed",
            last_attempt_at=attempted,
        )
    )
    session.add(
        CredentialSource(
            provider_id="anthropic",
            account_id=email,
            source_id="sidecar:keychain",
            source_type="keychain",
            source_label="Claude Code",
            credential_origin="keychain:Claude Code-credentials",
            sidecar_id="host-a",
            token_types_json="[]",
            health="healthy",
            last_attempt_at=attempted + timedelta(hours=1),
            last_success_at=attempted + timedelta(hours=1),
        )
    )
    session.commit()
    await cache.store(
        "anthropic",
        {"oauth_token": "live-oauth"},  # pragma: allowlist secret
        account_id=email,
        source_id="sidecar:keychain",
    )

    body = client.get("/api/v1/system/credentials", headers=_headers()).json()
    (provider,) = [p for p in body["providers"] if p["provider_id"] == "anthropic"]
    sources = {s["source_id"]: s for a in provider["accounts"] for s in a["sources"]}
    assert sources[f"config:anthropic:{email}"]["superseded"] is True
