"""Usage events of a merged-away account stay with the destination (#1664).

The sidecar keeps identifying its login as the merged-away id, so both its new
events and its replays of moved ones must resolve through the merge record.
"""

from __future__ import annotations

import json

import pytest
from sqlmodel import Session, select

from app.models.db import CredentialTag, ProviderConfig, UsageEvent, UsagePeriodRollup
from tests.integration.test_account_merge import (
    _add_provider_config,
    _admin_headers,
    _merge,
    _sign,
    client_fixture,  # noqa: F401 — fixture
    session_fixture,  # noqa: F401 — fixture
)

ALICE, BOB, CAROL = "alice@example.com", "bob@example.com", "carol@example.com"


@pytest.fixture(name="ingest_secret")
def ingest_secret_fixture(monkeypatch):
    """Pin INGEST_API_KEY so the sidecar push is accepted."""
    secret = "test-sidecar-secret-for-merge-events"  # pragma: allowlist secret
    monkeypatch.setattr("app.core.config.settings.INGEST_API_KEY", secret)
    return secret


def _push_events(client, secret: str, *event_ids: str, account_id: str = ALICE, **extra):
    events = [
        {
            "provider_id": "openrouter",
            "account_id": account_id,
            "account_source": "local",
            "event_id": event_id,
            "ts": "2026-12-01T10:00:00Z",
            "kind": "message",
            "tokens_input": 10,
            "tokens_output": 5,
            **extra,
        }
        for event_id in event_ids
    ]
    body = json.dumps({"provider": "sidecar", "sidecar_id": "dev-01", "events": events}).encode()
    ts, sig = _sign(body, secret)
    response = client.post(
        "/api/v1/fleet/ingest",
        content=body,
        headers={"X-Timestamp": ts, "X-Signature": sig, "Content-Type": "application/json"},
    )
    assert response.status_code == 200, response.text
    assert not response.json().get("events_error")
    return response


def _owners(session: Session) -> dict[str, str]:
    session.expire_all()
    return {row.event_id: row.account_id for row in session.exec(select(UsageEvent)).all()}


def _lifetime_messages(session: Session) -> dict[str, int]:
    """Messages per account in the all-up lifetime rollup, empty rows left out."""
    session.expire_all()
    rows = session.exec(
        select(UsagePeriodRollup).where(
            UsagePeriodRollup.period_type == "lifetime",
            UsagePeriodRollup.model_id == "",
            UsagePeriodRollup.sidecar_id == "",
        )
    ).all()
    return {row.account_id: row.msgs for row in rows if row.msgs}


def _accounts(session: Session, *account_ids: str) -> None:
    for account_id in account_ids:
        _add_provider_config(session, provider_id="openrouter", account_id=account_id)


def test_new_and_replayed_events_stay_with_the_destination(client, session, ingest_secret):
    _accounts(session, ALICE, BOB)
    _push_events(client, ingest_secret, "e1", "e2")
    assert _merge(client, "openrouter", ALICE, BOB).status_code == 200

    _push_events(client, ingest_secret, "e3")
    # Reordered: an identical signed body would be refused as a replayed request.
    _push_events(client, ingest_secret, "e2", "e1")

    assert _owners(session) == {"e1": BOB, "e2": BOB, "e3": BOB}
    assert _lifetime_messages(session) == {BOB: 3}


def test_a_chain_of_merges_takes_events_to_the_last_destination(client, session, ingest_secret):
    _accounts(session, ALICE, BOB, CAROL)
    _push_events(client, ingest_secret, "e1")
    assert _merge(client, "openrouter", ALICE, BOB).status_code == 200
    assert _merge(client, "openrouter", BOB, CAROL).status_code == 200

    _push_events(client, ingest_secret, "e1", "e2")
    _push_events(client, ingest_secret, "err", kind="error", error_reason="429")

    assert _owners(session) == {"e1": CAROL, "e2": CAROL, "err": CAROL}
    assert _lifetime_messages(session) == {CAROL: 2}


def test_an_identity_resolved_event_follows_the_merge(client, session, ingest_secret):
    _accounts(session, ALICE, BOB)
    assert _merge(client, "openrouter", ALICE, BOB).status_code == 200
    # A tag that still names the retired id, on an account row that is not archived.
    session.delete(
        session.exec(select(ProviderConfig).where(ProviderConfig.account_id == ALICE)).one()
    )
    session.add(
        CredentialTag(
            provider_id="openrouter",
            credential_origin="path:/home/u/auth.json",
            sidecar_id="dev-01",
            account_id=ALICE,
        )
    )
    session.commit()

    _push_events(
        client,
        ingest_secret,
        "e1",
        account_id="default",
        account_source="default",
        credential_origin="path:/home/u/auth.json",
    )

    assert _owners(session) == {"e1": BOB}


def test_a_redirect_tag_naming_a_merged_account_follows_the_merge(client, session, ingest_secret):
    for account_id in (ALICE, BOB):
        _add_provider_config(session, provider_id="antigravity", account_id=account_id)
    assert _merge(client, "antigravity", ALICE, BOB).status_code == 200
    # Written after the merge, naming the retired (archived, so parked) id.
    session.add(
        CredentialTag(
            provider_id="gemini",
            credential_origin="provider:gemini",
            sidecar_id="dev-01",
            account_id=ALICE,
            target_provider_id="antigravity",
        )
    )
    session.commit()

    _push_events(
        client,
        ingest_secret,
        "e1",
        provider_id="gemini",
        account_id="default",
        account_source="default",
    )

    assert _owners(session) == {"e1": BOB}


def test_after_an_unmerge_new_events_go_to_the_source_again(client, session, ingest_secret):
    _accounts(session, ALICE, BOB)
    assert _merge(client, "openrouter", ALICE, BOB).status_code == 200
    response = client.post(
        "/api/v1/system/provider-account-unmerge/apply",
        json={"provider_id": "openrouter", "source_account_id": ALICE},
        headers=_admin_headers(),
    )
    assert response.status_code == 200, response.text

    _push_events(client, ingest_secret, "e1")

    assert _owners(session) == {"e1": ALICE}
    assert _lifetime_messages(session) == {ALICE: 1}


def test_a_merge_of_default_does_not_claim_unattributed_events(client, session, ingest_secret):
    _accounts(session, "default", BOB)
    response = client.post(
        "/api/v1/system/provider-account-merge/apply",
        json={
            "provider_id": "openrouter",
            "source_account_id": "default",
            "destination_account_id": BOB,
            "confirm_shared_default": True,
        },
        headers=_admin_headers(),
    )
    assert response.status_code == 200, response.text

    _push_events(client, ingest_secret, "e1", account_id="default", account_source="default")

    # Held back for assignment, not billed to the destination.
    assert _owners(session) == {}
