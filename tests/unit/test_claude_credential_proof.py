"""The proof of which claude.ai account a server-held credential belongs to (#724)."""

from __future__ import annotations

import httpx
import pytest

from app.services import claude_credential_proof as proof_module
from app.services.claude_credential_proof import ClaudeProofError

ORG = "22222222-2222-4222-8222-222222222222"
COOKIE = "sk-ant-sid01-sample"  # pragma: allowlist secret
TOKEN = "sk-ant-oat01-sample"  # pragma: allowlist secret


@pytest.fixture
def prove(claude_proof):
    """The real proof (the suite-wide stub stays in place for everything else)."""
    return claude_proof.real


def _client(handler, calls: list[str]) -> httpx.AsyncClient:
    def upstream(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return handler(request)

    return httpx.AsyncClient(transport=httpx.MockTransport(upstream))


def _claude_ai(request: httpx.Request) -> httpx.Response:
    if request.url.path == "/api/account":
        return httpx.Response(200, json={"email_address": "Person@Example.com"})
    if request.url.path == "/api/organizations":
        return httpx.Response(200, json=[{"uuid": ORG, "name": "Org"}])
    if request.url.path == "/api/oauth/profile":
        return httpx.Response(200, json={"account": {"email": "person@example.com", "uuid": "u"}})
    return httpx.Response(200, json={"five_hour": {"utilization": 10}})


async def test_a_cookie_proves_the_member_email_and_its_organization(prove):
    calls: list[str] = []
    async with _client(_claude_ai, calls) as client:
        proof = await prove(cookie=COOKIE, client=client)

    assert proof.identity == "person@example.com"
    assert proof.organization_id == ORG
    assert proof.billing_type == "subscription"


async def test_an_oauth_token_proves_its_holder(prove):
    calls: list[str] = []
    async with _client(_claude_ai, calls) as client:
        proof = await prove(oauth_token=TOKEN, client=client)

    assert proof.identity == "person@example.com"
    assert proof.organization_id is None
    assert "/api/oauth/profile" in calls


async def test_an_inference_only_token_cannot_prove_anything(prove):
    """A `claude setup-token` token gets 403 on the profile: no identity, no retry."""
    calls: list[str] = []
    async with _client(lambda r: httpx.Response(403, json={}), calls) as client:
        with pytest.raises(ClaudeProofError) as raised:
            await prove(oauth_token=TOKEN, client=client)

    assert raised.value.status_code == 422
    assert "setup-token" in raised.value.message


@pytest.mark.parametrize(
    ("response", "status"),
    [
        (httpx.Response(401, json={}), 422),
        (httpx.Response(429, json={}), 503),
        (httpx.Response(500, json={}), 503),
        (httpx.Response(200, text="<html>", headers={"content-type": "text/html"}), 503),
    ],
)
async def test_a_cookie_that_proves_nothing_says_whether_to_retry(prove, response, status):
    calls: list[str] = []
    async with _client(lambda r: response, calls) as client:
        with pytest.raises(ClaudeProofError) as raised:
            await prove(cookie=COOKIE, client=client)

    assert raised.value.status_code == status


async def test_a_cookie_no_header_may_carry_is_refused_not_retried(prove):
    """A stray line break: no retry of the same value changes the answer."""
    calls: list[str] = []
    async with _client(_claude_ai, calls) as client:
        with pytest.raises(ClaudeProofError) as raised:
            await prove(cookie="sk-ant-sid01-a\nb", client=client)

    assert raised.value.status_code == 422
    assert calls == []


async def test_an_unreachable_claude_is_a_retry(prove):
    def offline(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("offline", request=request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(offline)) as client:
        with pytest.raises(ClaudeProofError) as raised:
            await prove(oauth_token=TOKEN, client=client)

    assert raised.value.status_code == 503


async def test_a_cookie_and_a_token_of_different_accounts_prove_nothing(prove):
    def two_people(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/oauth/profile":
            return httpx.Response(200, json={"account": {"email": "other@example.com"}})
        return _claude_ai(request)

    calls: list[str] = []
    async with _client(two_people, calls) as client:
        with pytest.raises(ClaudeProofError) as raised:
            await prove(cookie=COOKIE, oauth_token=TOKEN, client=client)

    assert raised.value.status_code == 422


async def test_a_proof_answers_again_without_asking_claude_but_a_failure_does_not(prove):
    calls: list[str] = []
    async with _client(_claude_ai, calls) as client:
        first = await prove(cookie=COOKIE, client=client)
        asked = len(calls)
        assert await prove(cookie=COOKIE, client=client) == first
    assert len(calls) == asked

    failures: list[str] = []
    async with _client(lambda r: httpx.Response(429, json={}), failures) as client:
        for _ in range(2):
            with pytest.raises(ClaudeProofError):
                await prove(oauth_token=TOKEN, client=client)
    assert failures.count("/api/oauth/profile") == 2


async def test_a_remembered_proof_expires(prove, monkeypatch):
    calls: list[str] = []
    now = [1000.0]
    monkeypatch.setattr(proof_module.time, "monotonic", lambda: now[0])
    async with _client(_claude_ai, calls) as client:
        await prove(cookie=COOKIE, client=client)
        asked = len(calls)
        now[0] += proof_module._PROOF_TTL_SECONDS + 1
        await prove(cookie=COOKIE, client=client)
    assert len(calls) == 2 * asked


async def test_no_credential_is_refused(prove):
    with pytest.raises(ClaudeProofError) as raised:
        await prove(cookie="  ", oauth_token=None)
    assert raised.value.status_code == 422


OTHER_ORG = "33333333-3333-4333-8333-333333333333"
THIRD_ORG = "44444444-4444-4444-8444-444444444444"


def _two_organizations(request: httpx.Request) -> httpx.Response:
    """A member of two organizations (#1427); a third is listed but never answers."""
    if request.url.path == "/api/organizations":
        return httpx.Response(
            200, json=[{"uuid": ORG, "name": "Team"}, {"uuid": OTHER_ORG, "name": "Personal"}]
        )
    return _claude_ai(request)


async def test_a_cookie_of_several_organizations_lists_them_and_binds_none(prove):
    async with _client(_two_organizations, []) as client:
        proof = await prove(cookie=COOKIE, client=client)

    assert proof.identity == "person@example.com"
    assert proof.organization_id is None
    assert proof.selection_required
    assert [org["id"] for org in proof.organizations] == [ORG, OTHER_ORG]


async def test_a_chosen_organization_binds_the_proof(prove):
    async with _client(_two_organizations, []) as client:
        proof = await prove(cookie=COOKIE, organization_id=OTHER_ORG, client=client)

    assert proof.organization_id == OTHER_ORG
    assert not proof.selection_required


async def test_an_organization_the_cookie_cannot_read_is_refused(prove):
    async with _client(_two_organizations, []) as client:
        with pytest.raises(ClaudeProofError) as raised:
            await prove(cookie=COOKIE, organization_id=THIRD_ORG, client=client)

    assert raised.value.status_code == 422


async def test_a_chosen_organization_that_did_not_answer_is_retried_later(prove):
    """An incomplete read may only have missed the chosen organization this once."""

    def flaky(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/organizations":
            return httpx.Response(
                200, json=[{"uuid": ORG, "name": "Team"}, {"uuid": OTHER_ORG, "name": "P"}]
            )
        if request.url.path == f"/api/organizations/{OTHER_ORG}/usage":
            return httpx.Response(502, json={})
        return _claude_ai(request)

    async with _client(flaky, []) as client:
        with pytest.raises(ClaudeProofError) as raised:
            await prove(cookie=COOKIE, organization_id=OTHER_ORG, client=client)

    assert raised.value.status_code == 503


@pytest.mark.parametrize(
    ("kwargs", "fragment"),
    [
        ({"oauth_token": TOKEN, "organization_id": ORG}, "session cookie"),
        ({"cookie": COOKIE, "organization_id": "not-a-uuid"}, "from the list"),
    ],
)
async def test_a_choice_without_a_cookie_or_of_no_organization_is_refused(prove, kwargs, fragment):
    async with _client(_two_organizations, []) as client:
        with pytest.raises(ClaudeProofError) as raised:
            await prove(client=client, **kwargs)

    assert raised.value.status_code == 422
    assert fragment in raised.value.message


async def test_a_cached_proof_never_answers_for_a_choice(prove):
    """The wizard previews without a choice, then saves with one: the save is proven."""
    calls: list[str] = []
    async with _client(_two_organizations, calls) as client:
        unchosen = await prove(cookie=COOKIE, client=client)
        chosen = await prove(cookie=COOKIE, organization_id=ORG, client=client)
        asked = len(calls)
        again = await prove(cookie=COOKIE, organization_id=ORG, client=client)

    assert unchosen.organization_id is None
    assert chosen.organization_id == ORG
    assert again == chosen
    assert len(calls) == asked
