"""A tagged GitHub origin that comes to hold another login is not published under the
old account, and an entry split keeps the operator's source switch (#536)."""

from __future__ import annotations

import pytest
from sqlmodel import Session, SQLModel, create_engine, select
from sqlmodel.pool import StaticPool

from app.models.db import CredentialSource, CredentialTag
from app.services import collector_github_identity as identity
from app.services.account_identity import credential_fingerprint, keyed_credential_origin
from app.services.account_merge_journal import ProviderAccountMerge
from app.services.collectors.base import normalize_account_id
from app.services.credential_sources import describe_origin, sidecar_source_id, touch_source
from app.services.credential_tags import CredentialTagRepo
from app.services.token_cache import TokenCache
from tests.fixtures.test_client import TestClient
from tests.integration._fleet_credentials_helpers import (
    _ingest,
    _isolated_ingest_key,  # noqa: F401 — autouse fixture
    client_fixture,  # noqa: F401 — fixture
    session_fixture,  # noqa: F401 — fixture
)

ORIGIN = "path:/home/u/.config/github-copilot/apps.json"


@pytest.fixture(name="db")
def db_fixture(monkeypatch):
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    monkeypatch.setattr("app.core.db.engine", engine)
    with Session(engine) as session:
        yield session


def _tag(session, account, sidecar_id="laptop", set_by="operator"):
    CredentialTagRepo.set_tag(
        session,
        provider_id="github",
        credential_origin=ORIGIN,
        account_id=account,
        sidecar_id=sidecar_id,
        set_by=set_by,
    )
    session.commit()


def _check(login, filed, sidecar_id="laptop"):
    return identity._check("github", filed, ORIGIN, sidecar_id, login)


def _account(session, sidecar_id="laptop"):
    session.expire_all()
    return CredentialTagRepo.get_account_id(
        session, provider_id="github", credential_origin=ORIGIN, sidecar_id=sidecar_id
    )


def test_another_login_behind_a_tag_moves_this_machine_only(db):
    _tag(db, "work", sidecar_id=None)  # a custom id: not comparable with a login

    assert _check("Alice", "work") == identity.PUBLISH
    assert _check(None, "work") == identity.WITHHOLD
    assert _check("bob", "work", "desktop") == identity.SWITCHED

    assert _account(db, "desktop") == "bob"
    assert _account(db) == "work"
    # A heartbeat with old hints still files the token under the previous account.
    assert _check("bob", "work", "desktop") == identity.WITHHOLD
    assert _check("bob", "bob", "desktop") == identity.PUBLISH


def test_an_automatic_tag_is_checked_before_any_login_was_recorded(db):
    _tag(db, "alice", set_by="identity_verification")

    assert _check("bob", "alice") == identity.SWITCHED
    assert _account(db) == "bob"


@pytest.mark.parametrize(
    "login", ["Torvalds", "A-Login-Longer-Than-Thirty-Two-Chars"], ids=["case", "hashed"]
)
def test_the_login_is_compared_in_the_form_the_account_is_filed_under(db, login):
    account = normalize_account_id(login)
    _tag(db, account, set_by="identity_verification")

    assert _check(login, account) == identity.PUBLISH
    assert _check(login, account) == identity.PUBLISH
    assert _account(db) == account


def test_a_switch_files_a_mixed_case_login_like_the_collector_does(db):
    _tag(db, "alice", set_by="identity_verification")

    assert _check("Bob", "alice") == identity.SWITCHED
    assert _account(db) == "bob"
    assert _check("Bob", "bob") == identity.PUBLISH


def test_a_merged_login_is_not_a_switch(db):
    db.add(
        ProviderAccountMerge(
            provider_id="github", source_account_id="alice", destination_account_id="work"
        )
    )
    _tag(db, "work", set_by="identity_verification")

    assert _check("alice", "work") == identity.PUBLISH


def test_re_saving_the_tag_forgets_the_recorded_login(db):
    _tag(db, "work")
    _check("alice", "work")
    _tag(db, "work")

    assert db.exec(select(CredentialTag)).one().verified_subject is None
    assert _check("bob", "work") == identity.PUBLISH


def test_every_entry_split_from_a_plain_source_keeps_its_switch(
    client: TestClient, session: Session, monkeypatch
):
    monkeypatch.setattr("app.api.endpoints.fleet_ingest.token_cache", TokenCache())
    touch_source(
        session,
        provider_id="github",
        account_id="default",
        source_id=sidecar_source_id("laptop", ORIGIN),
        source_type=describe_origin(ORIGIN)[0],
        source_label="apps.json",
        credential_origin=ORIGIN,
        sidecar_id="laptop",
    )
    row = session.exec(select(CredentialSource)).one()
    row.enabled, row.priority = False, 3
    session.commit()
    origins = [
        keyed_credential_origin(ORIGIN, credential_fingerprint(key)) for key in ("one", "two")
    ]
    cards = [
        {
            "service_name": "GitHub Copilot",
            "icon": "g",
            "remaining": "Token",
            "unit": "api_key",
            "provider_id": "github",
            "metadata": {
                "provider_id": "github",
                "api_key": f"ghu_{i}",
                "credential_origin": origin,
                "identity_pending": True,
            },
        }
        for i, origin in enumerate(origins)
    ]

    assert _ingest(client, "laptop", cards).status_code == 200

    session.expire_all()
    rows = session.exec(select(CredentialSource)).all()
    assert {r.credential_origin: (r.enabled, r.priority) for r in rows} == dict.fromkeys(
        origins, (False, 3)
    )
