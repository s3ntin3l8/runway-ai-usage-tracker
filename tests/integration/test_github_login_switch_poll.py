"""The failover loop asks ``/user`` for a tagged GitHub source and re-homes it (#536)."""

from __future__ import annotations

import httpx
import pytest
from sqlmodel import Session, select

from app.models.db import CredentialSource
from app.services.collector_manager import CollectorManager
from app.services.credentials.tags import CredentialTagRepo
from app.services.smart_collector import SmartCollector
from tests.integration._pending_identity_helpers import (
    SIDECAR,
    world_fixture,  # noqa: F401 — fixture
)

ORIGIN = "path:/home/u/.config/github-copilot/apps.json"
SOURCE_ID = f"sidecar:{SIDECAR}:{ORIGIN}"


def _github(login: str):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/copilot_internal/user":
            return httpx.Response(
                200,
                json={
                    "copilot_plan": "individual",
                    "quota_snapshots": {
                        "premium_interactions": {"entitlement": 300, "remaining": 200}
                    },
                    "quota_reset_date": "2099-01-01",
                },
            )
        if request.url.path == "/user":
            return httpx.Response(200, json={"login": login, "email": f"{login}@example.com"})
        return httpx.Response(404)

    return handler


@pytest.mark.asyncio
async def test_a_token_of_another_login_is_re_homed_and_not_published(world):
    engine, cache = world
    with Session(engine) as session:
        session.add(
            CredentialSource(
                provider_id="github",
                account_id="alice",
                source_id=SOURCE_ID,
                source_type="file",
                source_label="apps.json",
                credential_origin=ORIGIN,
                sidecar_id=SIDECAR,
            )
        )
        CredentialTagRepo.set_tag(
            session,
            provider_id="github",
            credential_origin=ORIGIN,
            account_id="alice",
            sidecar_id=SIDECAR,
        )
        session.commit()

    async def poll(login: str, token: str) -> list[dict]:
        await cache.store(
            "github",
            {"api_key": token},
            account_id="alice",
            account_label="Alice",  # a labelled collector must still ask /user
            source_id=SOURCE_ID,
            source=SIDECAR,
            source_metadata={"sidecar_id": SIDECAR, "credential_origin": ORIGIN},
        )
        manager = CollectorManager()
        cls, name, ttl = manager.collector_registry["github"]
        collector = cls(account_id="alice", account_label="Alice")
        collector.credential_account_id = "alice"
        manager.smart_collectors["github:alice"] = SmartCollector(
            collector=collector, collector_name=name, ttl=ttl
        )
        async with httpx.AsyncClient(transport=httpx.MockTransport(_github(login))) as client:
            return await manager._collect_with_source_failover("github:alice", client, {})

    assert await poll("alice", "ghu_alice")
    assert await poll("bob", "ghu_bob") == []

    with Session(engine) as session:
        tag = CredentialTagRepo.get(
            session, provider_id="github", credential_origin=ORIGIN, sidecar_id=SIDECAR
        )
        assert tag is not None and tag.account_id == "bob"
        assert session.exec(select(CredentialSource)).one().account_id == "bob"
    assert await cache.get_source_candidates("github", "alice") == []
    assert await cache.get_source_candidates("github", "bob")
