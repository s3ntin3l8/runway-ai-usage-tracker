"""The operator chooses the organization of a claude.ai session the server holds (#1427).

A session that reaches several organizations proves its member, but no organization: the
operator picks one, in the wizard (preview + save) or on the saved account (a pasted
cookie, or ``CLAUDE_SESSION_TOKEN``), and the choice is proven before it is stored.
"""

from __future__ import annotations

import pytest
from sqlmodel import select

from app.models.db import ProviderConfig
from tests.integration._multi_account_provider_config_helpers import (
    _admin_headers,
    client_fixture,  # noqa: F401 — fixture
    session_fixture,  # noqa: F401 — fixture
)

TEAM = "22222222-2222-4222-8222-222222222222"
PERSONAL = "33333333-3333-4333-8333-333333333333"
UNREACHABLE = "44444444-4444-4444-8444-444444444444"
COOKIE = "sk-ant-sid01-sample"  # pragma: allowlist secret
ACCOUNT = "person@example.com"
BASE = "/api/v1/system/provider-config"


def _put(client, account_id: str, body: dict):
    return client.put(f"{BASE}/anthropic/{account_id}", json=body, headers=_admin_headers())


def _row(session, account_id: str = ACCOUNT) -> ProviderConfig | None:
    session.expire_all()
    return session.exec(
        select(ProviderConfig).where(
            ProviderConfig.provider_id == "anthropic", ProviderConfig.account_id == account_id
        )
    ).first()


@pytest.fixture
def two_organizations(claude_proof):
    claude_proof.identity = ACCOUNT
    claude_proof.account_label = ACCOUNT
    claude_proof.organizations = [
        {"id": TEAM, "name": "Team"},
        {"id": PERSONAL, "name": "Personal"},
    ]
    return claude_proof


def test_the_preview_lists_the_organizations_to_choose_from(client, two_organizations):
    response = client.post(
        f"{BASE}/preview-account",
        json={"provider_id": "anthropic", "session_cookie": COOKIE},
        headers=_admin_headers(),
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["suggested_account_id"] == ACCOUNT
    assert [org["id"] for org in body["organizations"]] == [TEAM, PERSONAL]
    assert body["organization_required"] is True
    assert body["organization_id"] is None


def test_the_preview_proves_the_chosen_organization(client, two_organizations):
    response = client.post(
        f"{BASE}/preview-account",
        json={"provider_id": "anthropic", "session_cookie": COOKIE, "organization_id": PERSONAL},
        headers=_admin_headers(),
    )

    assert response.status_code == 200, response.text
    assert response.json()["organization_id"] == PERSONAL
    assert response.json()["organization_required"] is False
    assert two_organizations.calls[-1]["organization_id"] == PERSONAL


def test_a_pasted_session_saves_bound_to_the_chosen_organization(
    client, session, two_organizations
):
    response = _put(client, ACCOUNT, {"session_cookie": COOKIE, "organization_id": PERSONAL})

    assert response.status_code == 200, response.text
    row = _row(session)
    assert row is not None
    assert (row.claude_organization_id, row.session_cookie) == (PERSONAL, COOKIE)


def test_an_organization_the_session_cannot_reach_is_refused_and_nothing_is_stored(
    client, session, two_organizations
):
    response = _put(client, ACCOUNT, {"session_cookie": COOKIE, "organization_id": UNREACHABLE})

    assert response.status_code == 422, response.text
    assert _row(session) is None


def test_a_saved_session_of_several_organizations_lists_them_on_its_account(
    client, session, two_organizations
):
    assert _put(client, ACCOUNT, {"session_cookie": COOKIE}).status_code == 200
    assert _row(session).claude_organization_id is None

    response = client.get(
        f"{BASE}/anthropic/{ACCOUNT}/claude-organizations", headers=_admin_headers()
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert [org["id"] for org in body["organizations"]] == [TEAM, PERSONAL]
    assert (body["organization_required"], body["organization_id"]) == (True, None)
    # Proven against the session the account holds, which the browser never sees.
    assert two_organizations.calls[-1]["cookie"] == COOKIE


def test_an_organization_alone_binds_the_account_to_it(client, session, two_organizations):
    """The account form saves only the choice; the session it is proven with is stored."""
    assert _put(client, ACCOUNT, {"session_cookie": COOKIE}).status_code == 200

    response = _put(client, ACCOUNT, {"organization_id": TEAM})

    assert response.status_code == 200, response.text
    assert two_organizations.calls[-1] == {
        "cookie": COOKIE,
        "oauth_token": None,
        "organization_id": TEAM,
    }
    row = _row(session)
    assert (row.claude_organization_id, row.session_cookie) == (TEAM, COOKIE)


def test_an_organization_alone_is_refused_when_unreachable(client, session, two_organizations):
    assert _put(client, ACCOUNT, {"session_cookie": COOKIE}).status_code == 200

    assert _put(client, ACCOUNT, {"organization_id": UNREACHABLE}).status_code == 422
    assert _row(session).claude_organization_id is None


def test_an_account_bound_elsewhere_keeps_its_organization(client, session, two_organizations):
    assert _put(client, ACCOUNT, {"session_cookie": COOKIE, "organization_id": TEAM}).status_code
    response = _put(client, ACCOUNT, {"organization_id": PERSONAL})

    assert response.status_code == 409, response.text
    assert _row(session).claude_organization_id == TEAM


def test_an_account_without_a_server_session_has_no_organization_to_choose(
    client, session, two_organizations
):
    assert _put(client, ACCOUNT, {"account_label": "Person"}).status_code == 200

    assert _put(client, ACCOUNT, {"organization_id": TEAM}).status_code == 422
    listed = client.get(
        f"{BASE}/anthropic/{ACCOUNT}/claude-organizations", headers=_admin_headers()
    )
    assert listed.status_code == 422
    assert two_organizations.calls == []


def test_an_organization_for_a_missing_account_is_not_found(client, two_organizations):
    assert _put(client, ACCOUNT, {"organization_id": TEAM}).status_code == 404
    listed = client.get(
        f"{BASE}/anthropic/{ACCOUNT}/claude-organizations", headers=_admin_headers()
    )
    assert listed.status_code == 404


def test_a_session_that_now_belongs_to_someone_else_binds_nothing(
    client, session, two_organizations
):
    assert _put(client, ACCOUNT, {"session_cookie": COOKIE}).status_code == 200
    two_organizations.identity = "someone@example.com"

    assert _put(client, ACCOUNT, {"organization_id": TEAM}).status_code == 409
    listed = client.get(
        f"{BASE}/anthropic/{ACCOUNT}/claude-organizations", headers=_admin_headers()
    )
    assert listed.status_code == 409
    assert _row(session).claude_organization_id is None


def test_the_environment_session_is_proven_for_the_account_it_is_filed_under(
    client, session, two_organizations, monkeypatch
):
    from app.services import claude_server_sources

    monkeypatch.setenv(claude_server_sources.ENV_VARIABLE, COOKIE)
    monkeypatch.setattr(claude_server_sources, "_filed_account", lambda: ACCOUNT)
    session.add(ProviderConfig(provider_id="anthropic", account_id=ACCOUNT))
    session.commit()

    response = _put(client, ACCOUNT, {"organization_id": PERSONAL})

    assert response.status_code == 200, response.text
    assert two_organizations.calls[-1]["cookie"] == COOKIE
    row = _row(session)
    # The environment's session is never copied into the row; only the choice is.
    assert (row.claude_organization_id, row.session_cookie) == (PERSONAL, None)


@pytest.mark.parametrize(
    ("body", "held"),
    [
        ({"session_cookie": COOKIE}, True),
        ({"api_key": COOKIE}, True),
        ({"api_key": "sk-ant-oat01-sample"}, False),  # pragma: allowlist secret
    ],
)
def test_the_listing_says_whether_the_account_holds_a_session(
    client, two_organizations, body, held
):
    """The account form offers the choice only for a claude.ai session it can prove."""
    assert _put(client, ACCOUNT, body).status_code == 200

    providers = client.get("/api/v1/system/provider-configs", headers=_admin_headers()).json()[
        "providers"
    ]
    claude = next(p for p in providers if p["provider_id"] == "anthropic")
    account = next(a for a in claude["accounts"] if a["account_id"] == ACCOUNT)
    assert account["claude_session_held"] is held
