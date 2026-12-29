"""A unified Grok login is filed under the account ``GetMe`` names.

Real sidecar-shaped cards go through ``/fleet/ingest``, then the real poll (identity
verifier and promotion) runs against an isolated DB and a mocked upstream.
"""

from __future__ import annotations

import base64
import json
import time

import httpx
import pytest
from sqlmodel import Session, select

from app.core.db import get_session
from app.main import app
from app.models.db import (
    CredentialSource,
    LatestUsageContribution,
    PendingUsageEvent,
    UsageEvent,
)
from app.services.collector_manager import CollectorManager
from app.services.poller import BackgroundPoller
from tests.integration._fleet_credentials_helpers import (
    _isolated_ingest_key,  # noqa: F401 — fixture
    _sign,
)
from tests.integration._pending_identity_helpers import (
    BOB,
    SIDECAR,
    world_fixture,  # noqa: F401 — fixture
)

USER_ID = "user-9999"


def _jwt(claims: dict) -> str:
    def part(obj: dict) -> str:
        return base64.urlsafe_b64encode(json.dumps(obj).encode()).decode().rstrip("=")

    return f"{part({'alg': 'none'})}.{part({'exp': int(time.time()) + 3600, **claims})}.sig"


UNIFIED = _jwt({"iss": "https://authentication.cursor.sh", "sub": USER_ID})
OPENCODE = _jwt({"iss": "https://auth.x.ai", "sub": "xai-sub"})
UNIFIED_ORIGIN = "file:/home/u/.grok/auth.json#0123456789ab"
OPENCODE_ORIGIN = "path:/home/u/.local/share/opencode/auth.json#abcdef012345"


def _card(token: str, origin: str, account: str | None) -> dict:
    return {
        "service_name": "xAI (Grok)",
        "remaining": "Token",
        "unit": "oauth",
        "provider_id": "xai",
        "account_id": account,
        "metadata": {
            "provider_id": "xai",
            "xai_access": token,
            "credential_origin": origin,
            "identity_pending": account is None,
            **({"account_id": account} if account else {}),
        },
    }


def _event(event_id: str) -> dict:
    return {
        "provider_id": "xai",
        "account_id": "default",
        "account_source": "default",
        "credential_origin": UNIFIED_ORIGIN,
        "event_id": event_id,
        "ts": "2026-12-28T10:00:00Z",
        "kind": "message",
        "model_id": "grok-4.3",
        "tokens_input": 10,
        "tokens_output": 5,
    }


@pytest.fixture
async def fleet(world, monkeypatch):
    engine, _cache = world
    monkeypatch.setattr("app.services.poller.engine", engine)
    state = {"email": BOB, "me_status": 200, "hosts": {}}

    def upstream(request: httpx.Request) -> httpx.Response:
        token = request.headers["authorization"].split()[-1]
        state["hosts"].setdefault(token, set()).add(request.url.host)
        path = request.url.path
        if path.endswith("/GetMe"):
            return httpx.Response(state["me_status"], json={"email": state["email"]})
        if path.endswith("/GetCurrentPeriodUsage"):
            return httpx.Response(
                200,
                json={
                    "billingCycleStart": "1798154257766",
                    "billingCycleEnd": "1798759057766",
                    "planUsage": {"totalPercentUsed": 11.0},
                },
            )
        if path.endswith("/billing"):
            return httpx.Response(
                200,
                json={
                    "config": {
                        "currentPeriod": {
                            "type": "USAGE_PERIOD_TYPE_WEEKLY",
                            "end": "2026-12-31T00:00:00Z",
                        },
                        "creditUsagePercent": 11.0,
                    }
                },
            )
        return httpx.Response(404)

    upstream_client = httpx.AsyncClient(transport=httpx.MockTransport(upstream))
    manager = CollectorManager()
    manager.collector_registry = {"xai": manager.collector_registry["xai"]}
    monkeypatch.setattr("app.services.collector_manager.manager", manager)

    async def get_client():
        return upstream_client

    monkeypatch.setattr(manager, "_get_client", get_client)

    def session_override():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = session_override
    api = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")

    async def ingest(cards: list[dict], events: list[dict] | None = None) -> None:
        body = json.dumps(
            {"provider": "sidecar", "sidecar_id": SIDECAR, "metrics": cards, "events": events or []}
        ).encode()
        ts, sig = _sign(body)
        response = await api.post(
            "/api/v1/fleet/ingest",
            content=body,
            headers={"X-Timestamp": ts, "X-Signature": sig, "Content-Type": "application/json"},
        )
        assert response.status_code == 200, response.text

    async def poll() -> dict[str, int]:
        """Returns ``account -> number of live credits cards``."""
        for _ in range(3):
            await manager.sync_collectors(force=True)
            for smart in manager.smart_collectors.values():
                smart.ttl = 0
            cards = await manager.collect_all()
            BackgroundPoller._persist_poll(
                BackgroundPoller(), cards, manager.last_collection_outcomes
            )
        counts: dict[str, int] = {}
        with Session(engine) as session:
            for row in session.exec(select(LatestUsageContribution)).all():
                if json.loads(row.card_json).get("pct_used") is not None:
                    counts[row.account_id] = counts.get(row.account_id, 0) + 1
        return counts

    yield ingest, poll, state
    app.dependency_overrides.clear()
    await api.aclose()
    await upstream_client.aclose()
    await manager.close()


def _accounts(engine) -> set[str]:
    with Session(engine) as session:
        return {row.account_id for row in session.exec(select(CredentialSource)).all()}


@pytest.mark.parametrize("email", [BOB, "carol@example.com"])
async def test_the_unified_login_shares_an_account_only_with_the_same_email(world, fleet, email):
    ingest, poll, state = fleet
    engine, _cache = world
    state["email"] = email

    await ingest(
        [_card(OPENCODE, OPENCODE_ORIGIN, BOB), _card(UNIFIED, UNIFIED_ORIGIN, None)],
        [_event("xai|grok|s|1|m")],
    )
    with Session(engine) as session:
        # Held while the login is unresolved, not given to the other login's account.
        assert len(session.exec(select(PendingUsageEvent)).all()) == 1
        assert session.exec(select(UsageEvent)).all() == []

    counts = await poll()

    assert counts == ({BOB: 1} if email == BOB else {BOB: 1, email: 1})
    assert _accounts(engine) == {BOB, email}
    assert state["hosts"][UNIFIED] == {"api2.cursor.sh"}
    assert state["hosts"][OPENCODE] == {"cli-chat-proxy.grok.com"}

    # The sidecar resends once its hint resolves: the event follows the card.
    await ingest([], [_event("xai|grok|s|1|m")])
    with Session(engine) as session:
        assert [e.account_id for e in session.exec(select(UsageEvent)).all()] == [email]
        assert session.exec(select(PendingUsageEvent)).all() == []


async def test_a_failing_get_me_names_no_account_and_spares_other_logins(world, fleet, caplog):
    ingest, poll, state = fleet
    engine, _cache = world
    state["me_status"] = 500

    await ingest([_card(OPENCODE, OPENCODE_ORIGIN, BOB), _card(UNIFIED, UNIFIED_ORIGIN, None)])
    counts = await poll()

    assert counts == {BOB: 1}
    assert _accounts(engine) == {BOB, "default"}
    assert USER_ID not in caplog.text and UNIFIED not in caplog.text
