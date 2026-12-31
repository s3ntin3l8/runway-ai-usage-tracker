"""A Copilot CLI token from the Windows Credential Manager and a different ``gh`` token of
one login are one account (#1600): the server identifies both through ``/user``."""

from __future__ import annotations

from unittest.mock import patch

from sqlmodel import Session, select

from app.core.db import get_session
from app.main import app
from app.models.db import CredentialSource
from scripts import sidecar
from scripts.sidecar_pkg import wincred
from tests.fixtures.test_client import TestClient
from tests.integration._fleet_credentials_helpers import (
    _ingest,
    _isolated_ingest_key,  # noqa: F401 — autouse fixture
    _token_card,
)
from tests.integration._pending_identity_helpers import world_fixture  # noqa: F401 — fixture
from tests.integration.test_github_token_identity import (
    ALICE_TOKEN,
    USERS,
    poll,  # noqa: F401 — fixture
)

TARGET = "https://github.com:alice.copilot-cli"
CLI_TOKEN = "gho-fake-alice-copilot-cli"  # pragma: allowlist secret
GH_ORIGIN = "path:/c/Users/u/AppData/Roaming/GitHub CLI/hosts.yml"


def _copilot_card() -> dict:
    rules = sidecar.__REGISTRY__["providers"]["github"]["rules"]
    config = {"name": "GitHub Copilot", "rules": [r for r in rules if "target_prefix" in r]}
    with (
        patch.object(sidecar.platform, "system", return_value="Windows"),
        patch.object(wincred, "list_generic_targets", return_value=[TARGET]),
        patch.object(wincred, "read_credential_bytes", return_value=CLI_TOKEN.encode("utf-16-le")),
    ):
        cards, _ = sidecar.GenericCollector.collect_provider("github", config)
    (card,) = cards
    return {**card, "provider_id": "github"}


async def test_a_copilot_cli_token_and_a_gh_token_of_one_login_are_one_account(
    world,  # noqa: F811
    poll,  # noqa: F811
    monkeypatch,
):
    engine, _cache = world
    monkeypatch.setattr(
        "app.services.credentials.provider.credential_provider.get_github_data", dict
    )
    monkeypatch.setitem(USERS, CLI_TOKEN, ("alice", 290))

    def session_override():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = session_override
    try:
        copilot = _copilot_card()
        gh = _token_card("github", GH_ORIGIN, ALICE_TOKEN)
        response = _ingest(TestClient(app), "laptop", [copilot, gh])
        assert response.status_code == 200, response.text
    finally:
        app.dependency_overrides.clear()

    for _ in range(3):
        rows = await poll()

    assert rows == {"alice": 10.0}
    with Session(engine) as session:
        sources = session.exec(select(CredentialSource)).all()
    assert {s.credential_origin for s in sources} == {
        copilot["metadata"]["credential_origin"],
        GH_ORIGIN,
    }
    assert {s.account_id for s in sources} == {"alice"}
