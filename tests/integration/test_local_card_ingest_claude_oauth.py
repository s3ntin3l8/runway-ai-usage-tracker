"""Integration tests: Claude OAuth identity resolution during local card ingest."""

from unittest.mock import AsyncMock, patch

import pytest
from sqlmodel import select

from app.main import app
from app.models.db import (
    CredentialSource,
    ProviderConfig,
)
from tests.fixtures.test_client import TestClient
from tests.integration._local_card_ingest_helpers import (
    TEST_KEY,
    _ingest,
    session_fixture,  # noqa: F401 — fixture
)


@pytest.mark.parametrize("configured", [False, True])
def test_claude_oauth_email_requires_matching_account(session, configured):
    from app.services.credentials.sources import sidecar_source_id

    source_id = sidecar_source_id("test-host-01", "path:/home/user/.claude/.credentials.json")
    if configured:
        session.add(
            ProviderConfig(
                provider_id="anthropic",
                account_id="alice@example.com",
                enabled=True,
            )
        )
        session.commit()
    payload = {
        "provider": "anthropic-sidecar",
        "sidecar_id": "test-host-01",
        "metrics": [
            {
                "provider_id": "anthropic",
                "service_name": "Claude",
                "account_id": "alice@example.com",
                "remaining": "Token",
                "unit": "oauth",
                "metadata": {
                    "oauth_token": "claude-access-token",  # pragma: allowlist secret
                    "expiry_date": "1790784000000",
                    "credential_origin": "path:/home/user/.claude/.credentials.json",
                },
            }
        ],
        "events": [],
    }
    with (
        patch("app.core.config.settings") as mock_settings,
        patch("app.api.endpoints.fleet_ingest.token_cache") as mock_tc,
    ):
        mock_settings.INGEST_API_KEY = TEST_KEY
        mock_settings.INGEST_API_KEY_IS_INSECURE_DEFAULT = False
        mock_tc.store = AsyncMock(return_value="alice@example.com" if configured else source_id)
        mock_tc.remove_source = AsyncMock(return_value=False)
        mock_tc.get_source_candidates = AsyncMock(return_value=[])
        mock_tc.get_account_source_candidates = AsyncMock(return_value=[])
        _ingest(TestClient(app), payload)

    assert mock_tc.store.call_args.args[2] == ("alice@example.com" if configured else source_id)
    assert mock_tc.store.call_args.args[1]["expiry_date"] == "1790784000000"
    assert mock_tc.store.call_args.kwargs["source_metadata"]["identity_pending"] is not configured


@pytest.mark.asyncio
async def test_claude_oauth_source_moves_to_matching_account(session):
    from app.services.token_cache import TokenCache

    cache = TokenCache()
    origin = "path:/home/user/.claude/.credentials.json"
    payload = {
        "provider": "anthropic-sidecar",
        "sidecar_id": "test-host-01",
        "metrics": [
            {
                "provider_id": "anthropic",
                "service_name": "Claude",
                "account_id": "alice@example.com",
                "remaining": "Token",
                "unit": "oauth",
                "metadata": {
                    "oauth_token": "claude-access-token",  # pragma: allowlist secret
                    "credential_origin": origin,
                },
            }
        ],
        "events": [],
    }
    with (
        patch("app.core.config.settings") as mock_settings,
        patch("app.api.endpoints.fleet_ingest.token_cache", cache),
    ):
        mock_settings.INGEST_API_KEY = TEST_KEY
        mock_settings.INGEST_API_KEY_IS_INSECURE_DEFAULT = False
        _ingest(TestClient(app), payload)
        old_source = session.exec(select(CredentialSource)).one()
        assert old_source.account_id != "alice@example.com"

        session.add(
            ProviderConfig(
                provider_id="anthropic",
                account_id="alice@example.com",
                enabled=True,
            )
        )
        session.commit()
        _ingest(TestClient(app), payload)

    sources = session.exec(select(CredentialSource)).all()
    assert len(sources) == 1
    assert sources[0].id == old_source.id
    assert sources[0].account_id == "alice@example.com"
    assert await cache.get("anthropic", "alice@example.com") == {
        "oauth_token": "claude-access-token"
    }


@pytest.mark.asyncio
async def test_claude_oauth_resolution_retires_pending_cache_without_source_row(session):
    from app.services.credentials.sources import sidecar_source_id
    from app.services.token_cache import TokenCache

    host = "test-host-no-source-row"
    origin = "path:/home/user/.claude/.credentials.json"
    source_id = sidecar_source_id(host, origin)
    cache = TokenCache()
    await cache.store(
        "anthropic",
        {"oauth_token": "old-pending-token"},  # pragma: allowlist secret
        account_id=source_id,
        source_id=source_id,
        source_metadata={"sidecar_id": host, "identity_pending": True},
    )
    session.add(
        ProviderConfig(
            provider_id="anthropic",
            account_id="alice@example.com",
            enabled=True,
        )
    )
    session.commit()
    payload = {
        "provider": "anthropic-sidecar",
        "sidecar_id": host,
        "metrics": [
            {
                "provider_id": "anthropic",
                "service_name": "Claude",
                "account_id": "alice@example.com",
                "remaining": "Token",
                "unit": "oauth",
                "metadata": {
                    "oauth_token": "new-resolved-token",  # pragma: allowlist secret
                    "credential_origin": origin,
                },
            }
        ],
        "events": [],
    }
    with (
        patch("app.core.config.settings") as mock_settings,
        patch("app.api.endpoints.fleet_ingest.token_cache", cache),
    ):
        mock_settings.INGEST_API_KEY = TEST_KEY
        mock_settings.INGEST_API_KEY_IS_INSECURE_DEFAULT = False
        _ingest(TestClient(app), payload)

    rows = await cache.get_source_credentials("anthropic")
    assert [(row["account_id"], row["source_id"]) for row in rows] == [
        ("alice@example.com", source_id)
    ]
    assert await cache.get("anthropic", source_id) is None
    assert (await cache.get("anthropic", "alice@example.com"))["oauth_token"] == (
        "new-resolved-token"
    )
