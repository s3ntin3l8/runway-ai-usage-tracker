"""A browser switching members behind an opencode cookie tag is caught (#491)."""

from __future__ import annotations

import logging

import httpx
import pytest
from sqlmodel import Session, select

from app.models.db import CredentialSource
from app.services.credential_tags import CredentialTagRepo
from tests.integration.test_cookie_account_switch import (
    SIDECAR,
    _poll,
    _tagged_source,
    world,  # noqa: F401 — fixture
)

ACCOUNT = "opencode-seat-1"
ORIGIN = "cookie:opencode/session"
MEMBER_A = "usr_member_aaaa"
MEMBER_B = "usr_member_bbbb"
GO_STATUS = {
    "access": {
        "endsAt": "2099-01-01T00:00:00Z",
        "meters": {"week": {"usedMicroCents": 100_000_000, "limitMicroCents": 3_000_000_000}},
    }
}


def _console(members: dict[str, str | int | None], go: str = "wrk_1"):
    """``members`` maps a workspace to its ``orgs/current`` answer: a ``userId``, a status
    code, or ``None`` for a network error. Only ``go`` holds a Go plan."""

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        workspace = request.headers.get("x-org-id", "")
        if path == "/console/api/orgs":
            return httpx.Response(200, json=[{"id": wid} for wid in members])
        if path == "/console/api/go/status":
            return httpx.Response(200, json=GO_STATUS if workspace == go else {})
        if path == "/console/api/orgs/current":
            answer = members[workspace]
            if answer is None:
                raise httpx.ConnectError("offline", request=request)
            if isinstance(answer, int):
                return httpx.Response(answer)
            return httpx.Response(200, json={"userId": answer})
        return httpx.Response(404)

    return handler


async def _source(world):  # noqa: F811
    await _tagged_source(
        world,
        ACCOUNT,
        provider="opencode",
        origin=ORIGIN,
        tokens={"cookie_session": "fake-auth", "console_session": "fake-console"},
    )


def _state(engine):
    with Session(engine) as session:
        row = session.exec(
            select(CredentialSource).where(CredentialSource.provider_id == "opencode")
        ).one()
        tag = CredentialTagRepo.get(
            session, provider_id="opencode", credential_origin=ORIGIN, sidecar_id=SIDECAR
        )
        session.expunge(row)
        return row, tag


def _has_quota(result: list[dict]) -> bool:
    return any(
        card.get("window_type") == "weekly" and not card.get("error_type") for card in result
    )


@pytest.mark.asyncio
async def test_another_member_behind_the_cookie_drops_the_tag(world, caplog):  # noqa: F811
    engine, cache = world
    await _source(world)
    caplog.set_level(logging.DEBUG)

    assert _has_quota(await _poll(ACCOUNT, _console({"wrk_1": MEMBER_A}), "opencode"))
    assert _state(engine)[0].verified_subject == MEMBER_A

    result = await _poll(ACCOUNT, _console({"wrk_1": MEMBER_B}), "opencode")

    assert result == []
    row, tag = _state(engine)
    assert tag is None
    assert row.account_id == "default", "pending again"
    assert row.verified_subject is None
    assert await cache.get_source_candidates("opencode", ACCOUNT) == []
    assert MEMBER_A not in caplog.text and MEMBER_B not in caplog.text


@pytest.mark.asyncio
async def test_the_same_member_in_another_workspace_keeps_the_tag(world):  # noqa: F811
    engine, _ = world
    await _source(world)
    await _poll(ACCOUNT, _console({"wrk_1": MEMBER_A}), "opencode")

    members = {"wrk_1": MEMBER_A, "wrk_2": MEMBER_A}
    result = await _poll(ACCOUNT, _console(members, go="wrk_2"), "opencode")

    assert _has_quota(result)
    row, tag = _state(engine)
    assert tag is not None and row.verified_subject == MEMBER_A


@pytest.mark.asyncio
async def test_workspaces_naming_different_members_set_no_subject(world):  # noqa: F811
    engine, _ = world
    await _source(world)

    result = await _poll(ACCOUNT, _console({"wrk_1": MEMBER_A, "wrk_2": MEMBER_B}), "opencode")

    assert _has_quota(result)
    row, tag = _state(engine)
    assert tag is not None and row.verified_subject is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "members",
    [
        {"wrk_1": 500},
        {"wrk_1": 403},
        {"wrk_1": None},
        {"wrk_1": ""},
        {"wrk_1": MEMBER_B, "wrk_2": 500},
    ],
)
async def test_a_failing_member_lookup_keeps_the_cards_and_the_tag(world, members):  # noqa: F811
    engine, _ = world
    await _source(world)
    await _poll(ACCOUNT, _console({"wrk_1": MEMBER_A}), "opencode")

    result = await _poll(ACCOUNT, _console(members), "opencode")

    assert _has_quota(result)
    row, tag = _state(engine)
    assert tag is not None and row.verified_subject == MEMBER_A


@pytest.mark.asyncio
@pytest.mark.parametrize(("input_source", "expected"), [("config", None), ("sidecar", MEMBER_A)])
async def test_only_a_sidecar_cookie_records_a_subject(monkeypatch, input_source, expected):
    """A cookie pasted in Settings must not be read as the sidecar source's member."""
    from app.services.collectors.opencode import OpenCodeCollector

    collector = OpenCodeCollector(account_id="default")

    async def headers():
        return {"Cookie": "auth=fake"}, input_source

    monkeypatch.setattr(collector, "console_session_headers", headers)
    transport = httpx.MockTransport(_console({"wrk_1": MEMBER_A}))
    async with httpx.AsyncClient(transport=transport) as client:
        assert await collector._get_opencode_web(client)

    assert collector.verified_subject == expected
    assert collector._last_error_reason == "unknown"


@pytest.mark.asyncio
async def test_the_api_key_strategy_never_sets_a_subject(monkeypatch):
    from app.services.collectors.opencode import OpenCodeCollector

    collector = OpenCodeCollector(account_id="default")

    async def key():
        return "oc_sk_fake", "sidecar"  # pragma: allowlist secret

    monkeypatch.setattr(collector, "resolve_api_key", key)
    usage = {"usage": {"weekly": {"percent": 5}}}
    transport = httpx.MockTransport(lambda _request: httpx.Response(200, json=usage))
    async with httpx.AsyncClient(transport=transport) as client:
        assert await collector._get_opencode_api(client)

    assert collector.verified_subject is None
