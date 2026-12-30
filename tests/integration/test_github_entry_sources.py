"""Two GitHub accounts from one file are two sources on the server (#536)."""

from __future__ import annotations

import json

from sqlmodel import Session, select

from app.models.db import CredentialSource
from app.services.credentials.tags import CredentialTagRepo
from app.services.token_cache import TokenCache
from scripts import sidecar
from tests.fixtures.test_client import TestClient
from tests.integration._fleet_credentials_helpers import (
    _ingest,
    _isolated_ingest_key,  # noqa: F401 — autouse fixture
    _post_manifest,
    client_fixture,  # noqa: F401 — fixture
    session_fixture,  # noqa: F401 — fixture
)


def test_two_accounts_in_one_file_are_two_sources(
    client: TestClient, session: Session, monkeypatch, tmp_path
) -> None:
    monkeypatch.setattr("app.api.endpoints.fleet_ingest.token_cache", TokenCache())
    path = tmp_path / "apps.json"
    path.write_text(
        json.dumps(
            {
                "github.com:Iv1.b507a08c87ecfe98": {"oauth_token": "ghu_a"},
                "github.com:Iv23ctfURkiMfJ4xr5mv": {"oauth_token": "ghu_b"},
            }
        )
    )
    monkeypatch.setattr(sidecar, "expand_file_rule_paths", lambda _paths: [path])
    rules = [
        r
        for r in sidecar.__REGISTRY__["providers"]["github"]["rules"]
        if r["type"] == "file" and r.get("format") == "json"
    ]
    cards, blocked = sidecar.GenericCollector.collect_provider(
        "github", {"name": "GitHub Copilot", "rules": rules}
    )
    origins = {c["metadata"]["credential_origin"] for c in cards}
    assert len(origins) == 2
    plain = f"path:{path.resolve()}"
    CredentialTagRepo.set_tag(
        session, provider_id="github", credential_origin=plain, account_id="alice"
    )
    # A tag on one entry must not be carried to its sibling as a "rotation".
    tagged, untagged = sorted(origins)
    CredentialTagRepo.set_tag(
        session, provider_id="github", credential_origin=tagged, account_id="bob"
    )
    session.commit()

    assert _ingest(client, "laptop", cards).status_code == 200
    assert _post_manifest(client, {"sidecar_id": "laptop", "entries": blocked}).status_code == 200

    rows = session.exec(
        select(CredentialSource).where(CredentialSource.provider_id == "github")
    ).all()
    assert {row.credential_origin for row in rows} == origins
    assert len({row.source_id for row in rows}) == 2
    for origin, expected in ((tagged, "bob"), (untagged, None)):
        assert (
            CredentialTagRepo.get_account_id(
                session, provider_id="github", credential_origin=origin, sidecar_id="laptop"
            )
            == expected
        )
    pending = client.get("/api/v1/fleet/credentials/tags/pending")
    assert pending.status_code == 200
    # Read the parsed field: a Windows path is backslash-escaped in the raw JSON.
    listed = [e["credential_origin"] for e in pending.json()["items"]]
    assert listed == [untagged]
