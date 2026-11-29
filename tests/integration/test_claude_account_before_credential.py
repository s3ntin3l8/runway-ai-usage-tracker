"""A Claude account can exist before its credential does (#725).

The operator sets the account up by the identity a credential will later prove: a member's
email for claude.ai, an organization UUID for Console. The credential that proves the same
identity then attaches to it instead of creating a second account.
"""

from __future__ import annotations

from sqlmodel import select

from app.models.db import ProviderConfig
from tests.integration._multi_account_provider_config_helpers import (
    CONSOLE_ORG_ID,
    _admin_headers,
    _mock_console_access,
    client_fixture,  # noqa: F401 — fixture
    session_fixture,  # noqa: F401 — fixture
)

EMAIL = "person@example.com"
COOKIE = "sk-ant-sid01-sample"  # pragma: allowlist secret


def _put(client, provider_id: str, account_id: str, body: dict):
    return client.put(
        f"/api/v1/system/provider-config/{provider_id}/{account_id}",
        json=body,
        headers=_admin_headers(),
    )


def _account(client, provider_id: str, account_id: str) -> dict:
    providers = client.get("/api/v1/system/provider-configs").json()["providers"]
    provider = next(p for p in providers if p["provider_id"] == provider_id)
    return next(a for a in provider["accounts"] if a["account_id"] == account_id)


def _row(session, provider_id: str, account_id: str) -> ProviderConfig:
    session.expire_all()
    return session.exec(
        select(ProviderConfig).where(
            ProviderConfig.provider_id == provider_id, ProviderConfig.account_id == account_id
        )
    ).one()


def test_a_claude_account_is_set_up_by_email_and_awaits_its_credential(client, session):
    response = _put(
        client, "anthropic", EMAIL, {"account_label": "Work", "billing_type": "subscription"}
    )

    assert response.status_code == 200, response.text
    account = _account(client, "anthropic", EMAIL)
    assert account["awaiting_credential"] is True
    assert (account["account_label"], account["billing_type"]) == ("Work", "subscription")


def test_a_claude_account_without_a_credential_needs_an_email(client, session):
    """A hash or `default` is matched by no proof, so the account could never be found."""
    for account_id in ("default", "a" * 64, "not-an-email"):
        response = _put(client, "anthropic", account_id, {"account_label": "Work"})
        assert response.status_code == 422, (account_id, response.text)
        assert "email" in response.json()["detail"]


def test_an_email_label_still_names_a_new_placeholder_account(client, session):
    response = _put(client, "anthropic", "default", {"account_label": EMAIL})

    assert response.status_code == 200, response.text
    assert response.json()["account_id"] == EMAIL


def test_a_console_account_is_set_up_by_organization_and_awaits_its_cookie(client, session):
    response = _put(client, "anthropic_console", CONSOLE_ORG_ID, {"account_label": "API org"})

    assert response.status_code == 200, response.text
    assert _account(client, "anthropic_console", CONSOLE_ORG_ID)["awaiting_credential"] is True
    assert _put(client, "anthropic_console", "not-a-uuid", {}).status_code == 422


def test_the_cookie_that_proves_the_account_attaches_to_it(client, session, claude_proof):
    assert _put(client, "anthropic", EMAIL, {"account_label": "Work"}).status_code == 200
    claude_proof.identity = EMAIL
    claude_proof.billing_type = "pay_as_you_go"
    claude_proof.account_label = EMAIL

    preview = client.post(
        "/api/v1/system/provider-config/preview-account",
        json={"provider_id": "anthropic", "session_cookie": COOKIE},
        headers=_admin_headers(),
    )
    assert preview.status_code == 200, preview.text
    assert preview.json()["attach_to_existing"] is True
    response = _put(client, "anthropic", EMAIL, {"session_cookie": COOKIE})

    assert response.status_code == 200, response.text
    account = _account(client, "anthropic", EMAIL)
    assert account["awaiting_credential"] is False
    row = _row(session, "anthropic", EMAIL)
    # The operator's name stays; nobody priced the account, so the proof does.
    assert (row.account_label, row.billing_type, row.billing_type_source) == (
        "Work",
        "pay_as_you_go",
        "detected",
    )


def test_an_operator_model_survives_the_attaching_credential(client, session, claude_proof):
    assert _put(client, "anthropic", EMAIL, {"billing_type": "subscription"}).status_code == 200
    claude_proof.identity = EMAIL
    claude_proof.billing_type = "pay_as_you_go"

    assert _put(client, "anthropic", EMAIL, {"session_cookie": COOKIE}).status_code == 200

    row = _row(session, "anthropic", EMAIL)
    assert (row.billing_type, row.billing_type_source) == ("subscription", "operator")


def test_a_cookie_of_someone_else_never_attaches(client, session, claude_proof):
    assert _put(client, "anthropic", EMAIL, {"account_label": "Work"}).status_code == 200
    claude_proof.identity = "other@example.com"

    assert _put(client, "anthropic", EMAIL, {"session_cookie": COOKIE}).status_code == 409
    assert _account(client, "anthropic", EMAIL)["awaiting_credential"] is True


def test_a_console_cookie_attaches_to_its_organization(client, session, monkeypatch):
    _mock_console_access(monkeypatch)
    assert _put(client, "anthropic_console", CONSOLE_ORG_ID, {"account_label": "API"}).status_code

    response = _put(client, "anthropic_console", CONSOLE_ORG_ID, {"session_cookie": "sample"})

    assert response.status_code == 200, response.text
    assert _account(client, "anthropic_console", CONSOLE_ORG_ID)["awaiting_credential"] is False
    assert _row(session, "anthropic_console", CONSOLE_ORG_ID).account_label == "API"


def test_a_sidecar_proof_of_the_same_email_binds_the_set_up_account(client, session):
    """The verified-source path binds an existing row instead of creating a second one."""
    from app.services.collector_claude_identity import bind_claude_account

    assert _put(client, "anthropic", EMAIL, {"account_label": "Work"}).status_code == 200

    assert bind_claude_account(
        session,
        "anthropic",
        EMAIL,
        "22222222-2222-4222-8222-222222222222",
        account_label=EMAIL,
        billing_type="subscription",
    )
    session.commit()

    rows = session.exec(select(ProviderConfig).where(ProviderConfig.provider_id == "anthropic"))
    [row] = rows.all()
    assert (row.account_id, row.account_label) == (EMAIL, "Work")
    # A collection-time proof prices only a new account; an undecided one set up ahead of
    # its credential is left to the operator, or to Data Health's unpriced-account repair.
    assert (row.billing_type, row.billing_type_source) == ("unknown", None)
    assert row.claude_organization_id == "22222222-2222-4222-8222-222222222222"


def test_an_archived_account_does_not_await_anything(client, session):
    assert _put(client, "anthropic", EMAIL, {"account_label": "Work"}).status_code == 200
    assert _put(client, "anthropic", EMAIL, {"archived": True}).status_code == 200

    assert _account(client, "anthropic", EMAIL)["awaiting_credential"] is False


def test_an_account_no_credential_can_prove_does_not_await_one(client, session):
    """A credential-less `default` or hash row refuses every credential: waiting is a lie."""
    for account_id in ("default", "a" * 64):
        session.add(ProviderConfig(provider_id="anthropic", account_id=account_id))
    session.add(ProviderConfig(provider_id="anthropic_console", account_id="not-a-uuid"))
    session.commit()

    for provider_id, account_id in (
        ("anthropic", "default"),
        ("anthropic", "a" * 64),
        ("anthropic_console", "not-a-uuid"),
    ):
        assert _account(client, provider_id, account_id)["awaiting_credential"] is False


def test_attaching_to_an_archived_account_restores_it(client, session, claude_proof):
    """The wizard's attach step restores and enables the account it adds a credential to."""
    assert _put(client, "anthropic", EMAIL, {"account_label": "Work"}).status_code == 200
    assert _put(client, "anthropic", EMAIL, {"archived": True}).status_code == 200
    claude_proof.identity = EMAIL

    response = _put(
        client,
        "anthropic",
        EMAIL,
        {"session_cookie": COOKIE, "archived": False, "enabled": True},
    )

    assert response.status_code == 200, response.text
    row = _row(session, "anthropic", EMAIL)
    assert (row.archived, row.enabled, row.session_cookie) == (False, True, COOKIE)
    assert row.account_label == "Work"


def test_the_preview_says_whether_the_attach_target_collects(client, session, claude_proof):
    """Every caller learns an attach target is retired, not only the wizard's snapshot."""
    claude_proof.identity = EMAIL

    def preview() -> dict:
        response = client.post(
            "/api/v1/system/provider-config/preview-account",
            json={"provider_id": "anthropic", "session_cookie": COOKIE},
            headers=_admin_headers(),
        )
        assert response.status_code == 200, response.text
        return response.json()

    assert (preview()["target_archived"], preview()["target_enabled"]) == (False, False)
    assert _put(client, "anthropic", EMAIL, {"account_label": "Work"}).status_code == 200
    assert (preview()["target_archived"], preview()["target_enabled"]) == (False, True)
    assert _put(client, "anthropic", EMAIL, {"archived": True}).status_code == 200
    assert (preview()["target_archived"], preview()["target_enabled"]) == (True, False)


def test_other_providers_never_await_a_credential(client, session):
    assert _put(client, "openrouter", EMAIL, {"account_label": "Work"}).status_code == 200

    assert _account(client, "openrouter", EMAIL)["awaiting_credential"] is False
