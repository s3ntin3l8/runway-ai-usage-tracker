"""Shared fixtures and helpers for pending-identity verification tests."""

from __future__ import annotations

import sys

import httpx
import pytest
from sqlmodel import Session, SQLModel, create_engine, select

from app.models.db import CredentialSource, PendingCredentialTag
from app.services.collector_manager import CollectorManager
from app.services.credentials.tags import CredentialTagRepo
from app.services.smart_collector import SmartCollector
from app.services.token_cache import TokenCache

BOB = "bob@example.com"

SIDECAR = "host-a"

CLAUDE_COOKIE = "sk-ant-sid01-fake-cookie"  # pragma: allowlist secret

CHATGPT_COOKIE = "fake-next-auth-session"  # pragma: allowlist secret

CHATGPT_BEARER = "fake-chatgpt-bearer"  # pragma: allowlist secret


@pytest.fixture(name="world")
def world_fixture(monkeypatch, tmp_path):
    """Isolated DB + a fresh TokenCache wired into every module that imported the global."""
    from app.core.db import SQLITE_CONNECT_ARGS, configure_sqlite_engine

    # Real manager workers use concurrent Sessions; sharing one StaticPool
    # connection lets a reader roll back another worker's uncommitted writes.
    engine = create_engine(
        f"sqlite:///{tmp_path / 'pending-identity.db'}", connect_args=SQLITE_CONNECT_ARGS
    )
    configure_sqlite_engine(engine)
    SQLModel.metadata.create_all(engine)
    cache = TokenCache()
    # Load the native verifier before wiring imports, including on isolated -k runs.
    from app.services import (
        claude_oauth_verification,  # noqa: F401
        claude_verification,  # noqa: F401
    )

    for name, module in list(sys.modules.items()):
        # Never the defining module itself.
        if (
            name.startswith("app.")
            and name != "app.services.token_cache"
            and isinstance(getattr(module, "token_cache", None), TokenCache)
        ):
            monkeypatch.setattr(module, "token_cache", cache)
    monkeypatch.setattr("app.core.db.engine", engine)
    # The shared unit fixtures replace sqlmodel.Session with a mock; this test needs the real one.
    monkeypatch.setattr("sqlmodel.Session", Session)
    yield engine, cache
    engine.dispose()


async def _seed(world, provider: str, origin: str, tokens: dict):
    """File a pending sidecar source in the same slot as the ingest endpoint."""
    from app.services.credentials.sources import pending_cache_slot

    engine, cache = world
    source_id = f"sidecar:{SIDECAR}:{origin}"
    account_id = pending_cache_slot(provider, source_id)
    with Session(engine) as session:
        session.add(
            CredentialSource(
                provider_id=provider,
                account_id=account_id,
                source_id=source_id,
                source_type="cookie",
                source_label=SIDECAR,
                credential_origin=origin,
                sidecar_id=SIDECAR,
            )
        )
        session.add(
            PendingCredentialTag(sidecar_id=SIDECAR, provider_id=provider, credential_origin=origin)
        )
        session.commit()
    await cache.store(
        provider,
        tokens,
        account_id=account_id,
        source_id=source_id,
        source=SIDECAR,
        source_metadata={
            "source_type": "cookie",
            "sidecar_id": SIDECAR,
            "credential_origin": origin,
            "identity_pending": True,
        },
    )
    return source_id


def _verifier(manager: CollectorManager, provider: str):
    cls, name, ttl = manager.collector_registry[provider]
    collector = cls(account_id="default")
    collector.credential_account_id = "default"
    key = f"{provider}:default:identity-pending"
    manager.smart_collectors[key] = SmartCollector(
        collector=collector, collector_name=name, ttl=ttl
    )
    return key


async def _verify(provider: str, handler) -> list[dict]:
    manager = CollectorManager()
    key = _verifier(manager, provider)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        return await manager._collect_with_source_failover(key, client, {})


def _outcome(engine, provider: str, source_id: str):
    with Session(engine) as session:
        source = session.exec(
            select(CredentialSource).where(
                CredentialSource.provider_id == provider, CredentialSource.source_id == source_id
            )
        ).one()
        tag = CredentialTagRepo.get(
            session,
            provider_id=provider,
            credential_origin=source.credential_origin,
            sidecar_id=SIDECAR,
        )
        return source.account_id, tag


CLAUDE_ORG = "11111111-1111-4111-8111-111111111111"

CLAUDE_USAGE = {"five_hour": {"utilization": 10.0, "resets_at": "2099-01-01T00:00:00Z"}}


def _claude_web(*, orgs_status: int = 200, email: str = BOB):
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/organizations":
            return httpx.Response(
                orgs_status, json=[{"uuid": "11111111-1111-4111-8111-111111111111", "name": "Org"}]
            )
        if path == "/api/account":
            return httpx.Response(200, json={"email_address": email})
        if path.endswith("/usage"):
            return httpx.Response(200, json=CLAUDE_USAGE)
        return httpx.Response(404)

    return handler


CHATGPT_USAGE = {
    "email": BOB,
    "plan_type": "plus",
    "rate_limit": {
        "primary_window": {
            "used_percent": 10,
            "limit_window_seconds": 18000,
            "reset_after_seconds": 3600,
        }
    },
}


def _chatgpt(seen: list[httpx.Request], *, email: str | None = BOB):
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path == "/api/auth/session":
            return httpx.Response(200, json={"accessToken": CHATGPT_BEARER})
        if request.url.path == "/backend-api/wham/usage":
            body = dict(CHATGPT_USAGE)
            if email is None:
                body.pop("email")
            else:
                body["email"] = email
            return httpx.Response(200, json=body)
        return httpx.Response(404)

    return handler
