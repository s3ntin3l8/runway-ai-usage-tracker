"""A Claude credential pasted in Settings saves onto the account Claude proves it belongs to.

Issue #724: a credential the server holds without a sidecar used to be stored under
whatever id the request named (a hash of the secret, ``default``, or a typed email), so
nothing tied it to the account it actually belongs to.
"""

from __future__ import annotations

import pytest
from sqlmodel import select

from app.models.db import ProviderConfig
from app.services.token_cache import token_cache
from tests.integration._multi_account_provider_config_helpers import (
    _admin_headers,
    client_fixture,  # noqa: F401 — fixture
    session_fixture,  # noqa: F401 — fixture
)

ORG = "22222222-2222-4222-8222-222222222222"
OTHER_ORG = "33333333-3333-4333-8333-333333333333"
COOKIE = "sk-ant-sid01-sample"  # pragma: allowlist secret
HASH_ID = "a" * 64


def _put(client, account_id: str, body: dict):
    return client.put(
        f"/api/v1/system/provider-config/anthropic/{account_id}",
        json=body,
        headers=_admin_headers(),
    )


def _row(session, account_id: str) -> ProviderConfig | None:
    session.expire_all()
    return session.exec(
        select(ProviderConfig).where(
            ProviderConfig.provider_id == "anthropic", ProviderConfig.account_id == account_id
        )
    ).first()


@pytest.fixture
def proves_person(claude_proof):
    claude_proof.identity = "person@example.com"
    claude_proof.organization_id = ORG
    claude_proof.account_label = "person@example.com"
    claude_proof.billing_type = "subscription"
    return claude_proof


def test_a_matching_credential_saves_names_prices_and_binds_the_account(
    client, session, proves_person
):
    response = _put(client, "person@example.com", {"session_cookie": COOKIE})

    assert response.status_code == 200, response.text
    row = _row(session, "person@example.com")
    assert row is not None
    assert row.claude_organization_id == ORG
    assert row.account_label == "person@example.com"
    assert (row.billing_type, row.billing_type_source) == ("subscription", "detected")


def test_a_placeholder_id_takes_the_proven_identity(client, session, proves_person):
    """The wizard's hash or ``default`` suggestion is only a name until Claude answers."""
    response = _put(client, HASH_ID, {"session_cookie": COOKIE})

    assert response.status_code == 200, response.text
    assert response.json()["account_id"] == "person@example.com"
    assert response.json()["original_account_id"] == HASH_ID
    assert _row(session, HASH_ID) is None
    assert _row(session, "person@example.com") is not None


def test_a_typed_email_label_does_not_override_the_proven_identity(client, session, proves_person):
    response = _put(
        client, "default", {"session_cookie": COOKIE, "account_label": "someone@example.com"}
    )

    assert response.status_code == 200, response.text
    assert response.json()["account_id"] == "person@example.com"
    assert _row(session, "someone@example.com") is None


async def test_a_credential_of_another_account_is_refused_and_nothing_is_stored(
    client, session, proves_person
):
    response = _put(client, "other@example.com", {"session_cookie": COOKIE})

    assert response.status_code == 409
    assert "person@example.com" in response.json()["detail"]
    assert _row(session, "other@example.com") is None
    assert _row(session, "person@example.com") is None
    assert await token_cache.get("anthropic", "other@example.com") is None


def test_an_existing_account_never_takes_another_accounts_credential(
    client, session, proves_person
):
    session.add(ProviderConfig(provider_id="anthropic", account_id="other@example.com"))
    session.commit()

    response = _put(client, "other@example.com", {"session_cookie": COOKIE})

    assert response.status_code == 409
    assert _row(session, "other@example.com").session_cookie is None


def test_a_legacy_placeholder_account_is_pointed_at_a_merge(client, session, proves_person):
    """An account kept under a hash is not silently re-keyed: moving history is a merge."""
    session.add(ProviderConfig(provider_id="anthropic", account_id=HASH_ID))
    session.commit()

    response = _put(client, HASH_ID, {"session_cookie": COOKIE})

    assert response.status_code == 409
    assert "merge" in response.json()["detail"]
    assert _row(session, HASH_ID).session_cookie is None
    assert _row(session, "person@example.com") is None


async def test_nothing_is_stored_when_claude_cannot_be_asked(client, session, claude_proof):
    claude_proof.error = ("Claude connection unavailable. Try again.", 503)

    response = _put(client, "person@example.com", {"session_cookie": COOKIE})

    assert response.status_code == 503
    assert _row(session, "person@example.com") is None
    assert await token_cache.get("anthropic", "person@example.com") is None


def test_an_inference_only_token_is_refused_with_the_reason(client, session, claude_proof):
    claude_proof.error = ("This OAuth token cannot read its own account", 422)

    response = _put(
        client,
        "person@example.com",
        {"api_key": "sk-ant-oat01-sample"},  # pragma: allowlist secret
    )

    assert response.status_code == 422
    assert "cannot read its own account" in response.json()["detail"]
    assert claude_proof.calls == [
        {"cookie": None, "oauth_token": "sk-ant-oat01-sample"}  # pragma: allowlist secret
    ]


def test_a_session_key_pasted_as_the_api_key_is_proven_as_a_cookie(client, session, proves_person):
    response = _put(client, "person@example.com", {"api_key": COOKIE})

    assert response.status_code == 200, response.text
    assert proves_person.calls == [{"cookie": COOKIE, "oauth_token": None}]


def test_edits_that_store_no_new_credential_ask_claude_nothing(client, session, proves_person):
    assert _put(client, "person@example.com", {"session_cookie": COOKIE}).status_code == 200
    proves_person.calls.clear()

    for body in (
        {"account_label": "Work"},
        {"billing_type": "pay_as_you_go"},
        {"session_cookie": COOKIE},  # the value already stored
        {"clear_session_cookie": True},
    ):
        assert _put(client, "person@example.com", body).status_code == 200, body
    assert proves_person.calls == []


def test_a_cookie_of_another_organization_is_refused(client, session, proves_person):
    """The collectors read only the account's organization: it would never be collected."""
    session.add(
        ProviderConfig(
            provider_id="anthropic",
            account_id="person@example.com",
            claude_organization_id=OTHER_ORG,
        )
    )
    session.commit()

    response = _put(client, "person@example.com", {"session_cookie": COOKIE})

    assert response.status_code == 409
    assert "organization" in response.json()["detail"]
    row = _row(session, "person@example.com")
    assert (row.claude_organization_id, row.session_cookie) == (OTHER_ORG, None)


def test_a_cookie_of_several_organizations_proves_none_and_is_accepted(
    client, session, proves_person
):
    proves_person.organization_id = None
    session.add(
        ProviderConfig(
            provider_id="anthropic",
            account_id="person@example.com",
            claude_organization_id=OTHER_ORG,
        )
    )
    session.commit()

    assert _put(client, "person@example.com", {"session_cookie": COOKIE}).status_code == 200
    assert _row(session, "person@example.com").claude_organization_id == OTHER_ORG


def test_an_operator_label_and_model_are_kept(client, session, proves_person):
    response = _put(
        client,
        "person@example.com",
        {"session_cookie": COOKIE, "account_label": "Work", "billing_type": "pay_as_you_go"},
    )

    assert response.status_code == 200, response.text
    row = _row(session, "person@example.com")
    assert row.account_label == "Work"
    assert (row.billing_type, row.billing_type_source) == ("pay_as_you_go", "operator")
