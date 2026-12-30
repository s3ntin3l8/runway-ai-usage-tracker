"""A GitHub login is remembered for the token it was read with, and no other (#1656).

Runs the real poll (``collect_all`` with ``sync_collectors``, the identity verifier and
promotion) and ``_persist_poll`` against an isolated DB and a mocked GitHub.
"""

from __future__ import annotations

import json

import httpx
import pytest
from sqlmodel import Session, select

from app.models.db import LatestUsageContribution
from app.services.collector_manager import CollectorManager
from app.services.collectors.github import GitHubCollector
from app.services.poller import BackgroundPoller
from tests.integration._pending_identity_helpers import (
    _outcome,
    _seed,
    world_fixture,  # noqa: F401 — fixture
)

ALICE_TOKEN = "gho-fake-alice"  # pragma: allowlist secret
BOB_TOKEN = "gho-fake-bob"  # pragma: allowlist secret
USERS = {ALICE_TOKEN: ("alice", 290), BOB_TOKEN: ("bob", 7)}


def _github(request: httpx.Request) -> httpx.Response:
    login, remaining = USERS[request.headers["authorization"].split()[-1]]
    if request.url.path == "/user":
        return httpx.Response(200, json={"login": login, "email": f"{login}@example.com"})
    if request.url.path == "/copilot_internal/user":
        return httpx.Response(
            200,
            json={
                "copilot_plan": "individual",
                "quota_reset_date_utc": "2099-01-01T00:00:00Z",
                "quota_snapshots": {"chat": {"remaining": remaining, "entitlement": 300}},
            },
        )
    return httpx.Response(404)


@pytest.fixture
async def poll(world, monkeypatch):
    """One server poll of GitHub only, persisted; returns the live ``account -> used``."""
    engine, _cache = world
    monkeypatch.setattr("app.services.poller.engine", engine)
    client = httpx.AsyncClient(transport=httpx.MockTransport(_github))
    manager = CollectorManager()
    manager.collector_registry = {"github": manager.collector_registry["github"]}

    async def get_client():
        return client

    monkeypatch.setattr(manager, "_get_client", get_client)

    async def run() -> dict[str, float]:
        await manager.sync_collectors(force=True)
        # Each poll stands for one after the collectors' TTL ran out.
        for smart in manager.smart_collectors.values():
            smart.ttl = 0
        cards = await manager.collect_all()
        BackgroundPoller._persist_poll(BackgroundPoller(), cards, manager.last_collection_outcomes)
        with Session(engine) as session:
            rows = session.exec(select(LatestUsageContribution)).all()
        return {row.account_id: json.loads(row.card_json)["used_value"] for row in rows}

    yield run
    await client.aclose()
    await manager.close()


async def test_two_pending_sources_are_promoted_to_their_own_logins(world, poll, monkeypatch):
    engine, _cache = world
    monkeypatch.setattr(
        "app.services.credentials.provider.credential_provider.get_github_data", dict
    )
    alice = await _seed(world, "github", "env:GITHUB_TOKEN", {"api_key": ALICE_TOKEN})
    bob = await _seed(world, "github", "env:GH_TOKEN", {"api_key": BOB_TOKEN})

    for _ in range(3):
        rows = await poll()

    assert _outcome(engine, "github", alice)[0] == "alice"
    assert _outcome(engine, "github", bob)[0] == "bob"
    assert rows == {"alice": 10.0, "bob": 293.0}


async def test_a_new_device_flow_login_is_filed_under_the_new_user(poll, monkeypatch, tmp_path):
    from app.api.endpoints.github_oauth import save_token
    from app.core.config import settings

    monkeypatch.setenv("RUNWAY_CONFIG_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "GITHUB_OAUTH_PATH", str(tmp_path / "github_oauth.json"))
    for name in ("GITHUB_TOKEN", "GH_TOKEN"):
        monkeypatch.delenv(name, raising=False)

    await save_token({"access_token": ALICE_TOKEN})
    assert await poll() == {"alice": 10.0}

    await save_token({"access_token": BOB_TOKEN})
    assert await poll() == {"alice": 10.0, "bob": 293.0}


async def test_reset_makes_the_collector_ask_github_again_who_the_token_is(monkeypatch):
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        return _github(request)

    collector = GitHubCollector()

    async def token() -> str:
        return ALICE_TOKEN

    monkeypatch.setattr(collector, "_get_token", token)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        await collector.collect(client)
        await collector.reset()
        await collector.collect(client)

    assert seen.count("/user") == 2
    assert collector.account_id == "alice"
