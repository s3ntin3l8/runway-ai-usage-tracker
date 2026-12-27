"""Smoke tests for Gemini collectors."""

import json
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from app.services.collectors.gemini import GeminiCollector


@pytest.mark.asyncio
async def test_gemini_api_no_token_returns_empty():
    """When no valid token is available, api strategy returns empty list."""
    collector = GeminiCollector()

    with patch.object(collector, "_get_valid_token", AsyncMock(return_value=None)):
        client = AsyncMock(spec=httpx.AsyncClient)
        result = await collector._collect_via_api(client)
    assert result == []


@pytest.mark.asyncio
async def test_gemini_api_success():
    """Valid API response produces quota cards."""
    collector = GeminiCollector()

    tier_resp = MagicMock()
    tier_resp.status_code = 200
    tier_resp.headers = {}
    tier_resp.json.return_value = {
        "currentTier": {"id": "standard-tier", "name": "Gemini Code Assist"},
        "cloudaicompanionProject": "test-project-123",
    }

    quota_resp = MagicMock()
    quota_resp.status_code = 200
    quota_resp.headers = {}
    quota_resp.json.return_value = {
        "buckets": [
            {
                "modelId": "gemini-2.5-flash",
                "remainingFraction": 0.8,
                "resetTime": "2026-05-01T00:00:00Z",
            }
        ]
    }

    with patch.object(collector, "_get_valid_token", AsyncMock(return_value="tok")):
        with patch(
            "app.services.collectors.gemini_api.http_request_with_retry",
            AsyncMock(side_effect=[tier_resp, quota_resp]),
        ):
            client = AsyncMock(spec=httpx.AsyncClient)
            result = await collector._collect_via_api(None)

            assert len(result) == 1
            assert result[0]["service_name"] == "Gemini Flash"
            assert result[0]["remaining"] == "20%"
    assert result[0]["data_source"] == "api"
    assert result[0]["model_id"] == "flash"


@pytest.mark.asyncio
async def test_gemini_api_retries_once_on_401():
    """A 401 (stale token) triggers one forced refresh + retry, not a failed collect."""
    collector = GeminiCollector()

    tier_401 = MagicMock()
    tier_401.status_code = 401
    tier_401.headers = {}

    tier_ok = MagicMock()
    tier_ok.status_code = 200
    tier_ok.headers = {}
    tier_ok.json.return_value = {
        "currentTier": {"id": "standard-tier"},
        "cloudaicompanionProject": "proj",
    }

    quota_ok = MagicMock()
    quota_ok.status_code = 200
    quota_ok.headers = {}
    quota_ok.json.return_value = {
        "buckets": [{"modelId": "gemini-2.5-flash", "remainingFraction": 0.8}]
    }

    # First token is the stale one; the forced refresh returns a fresh one.
    get_token = AsyncMock(side_effect=["stale", "fresh"])
    http = AsyncMock(side_effect=[tier_401, tier_ok, quota_ok])

    with patch.object(collector, "_get_valid_token", get_token):
        with patch("app.services.collectors.gemini_api.http_request_with_retry", http):
            result = await collector._collect_via_api(AsyncMock(spec=httpx.AsyncClient))

    assert len(result) == 1
    assert result[0]["model_id"] == "flash"
    # Forced refresh happened (force_refresh=True on the second call).
    assert get_token.await_args_list[-1].kwargs.get("force_refresh") is True
    # loadCodeAssist (401 → retry) + retrieveUserQuota = 3 HTTP calls.
    assert http.await_count == 3


class TestGeminiEnrichment:
    """Tests for Gemini reset_at-aware enrichment."""

    def test_capture_primary_metadata_extracts_reset_per_model(self):
        """_capture_primary_metadata should store reset_at keyed by model_id."""
        collector = GeminiCollector()
        primary = [
            {"model_id": "flash", "reset_at": "2026-05-01T00:00:00+00:00"},
            {"model_id": "pro", "reset_at": "2026-05-02T00:00:00+00:00"},
        ]
        collector._capture_primary_metadata(primary)

        assert hasattr(collector, "_window_resets")
        assert "flash" in collector._window_resets
        assert "pro" in collector._window_resets
        assert collector._window_resets["flash"] == datetime(2026, 5, 1, 0, 0, tzinfo=UTC)
        assert collector._window_resets["pro"] == datetime(2026, 5, 2, 0, 0, tzinfo=UTC)

    def test_enrich_results_matches_by_model_id(self):
        """_enrich_results should match Gemini enrichment dicts to primary cards by model_id."""
        collector = GeminiCollector()

        primary = [
            {"service_name": "Gemini", "model_id": "flash", "detail": "20% used"},
            {"service_name": "Gemini", "model_id": "pro", "detail": "10% used"},
        ]
        enrichment = [
            {
                "service_name": "Gemini",
                "model_id": "flash",
                "_enrichment_detail": "in: 100 out: 50",
                "token_usage": {"input": 100, "output": 50, "total": 150},
                "msgs": 1,
            },
            {
                "service_name": "Gemini",
                "model_id": "pro",
                "_enrichment_detail": "in: 200 out: 100",
                "token_usage": {"input": 200, "output": 100, "total": 300},
                "msgs": 1,
            },
        ]

        result = collector._enrich_results(primary, enrichment)
        by_model = {r["model_id"]: r for r in result}

        assert "in: 100 out: 50" in by_model["flash"]["detail"]
        assert by_model["flash"]["token_usage"]["input"] == 100
        assert "in: 200 out: 100" in by_model["pro"]["detail"]
        assert by_model["pro"]["token_usage"]["input"] == 200

    def test_enrich_results_prevents_cross_pollination(self):
        """Specific model enrichment should NOT pollute other cards via generic fallbacks."""
        collector = GeminiCollector()

        primary = [
            {"service_name": "Gemini", "model_id": "flash", "detail": "20% used"},
            {"service_name": "Gemini", "model_id": "pro", "detail": "10% used"},
        ]
        # Only provide enrichment for "pro"
        enrichment = [
            {
                "service_name": "Gemini",
                "model_id": "pro",
                "_enrichment_detail": "in: 200 out: 100",
                "token_usage": {"input": 200, "output": 100, "total": 300},
                "msgs": 1,
            },
        ]

        result = collector._enrich_results(primary, enrichment)
        by_model = {r["model_id"]: r for r in result}

        # Pro should be enriched
        assert "in: 200 out: 100" in by_model["pro"]["detail"]
        assert by_model["pro"]["token_usage"]["input"] == 200

        # Flash should NOT be enriched with pro's data
        assert "in: 200 out: 100" not in by_model["flash"]["detail"]
        assert "token_usage" not in by_model["flash"]


# --- the default (no account_id) collector works from the cached bundle alone (#551) ---------


def _expired_gemini_bundle() -> dict[str, str]:
    return {
        "oauth_token": "ya29.stale",
        "refresh_token": "1//rt",
        "expiry_date": str(int((datetime.now(UTC) - timedelta(minutes=5)).timestamp() * 1000)),
    }


@pytest.mark.asyncio
async def test_default_gemini_collector_reads_only_the_cached_bundle(tmp_path, monkeypatch):
    """No file mode: a planted ``~/.gemini/oauth_creds.json`` is ignored, the sidecar-pushed
    bundle in the token cache is the credential, and its label is adopted."""
    from app.services.token_cache import TokenCache

    home = tmp_path / "home"
    (home / ".gemini").mkdir(parents=True)
    (home / ".gemini" / "oauth_creds.json").write_text(
        json.dumps({"access_token": "FILE-TOKEN", "expiry_date": 9999999999999})
    )
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    cache = TokenCache()
    await cache.store(
        "gemini",
        {"oauth_token": "ya29.cached", "expiry_date": "9999999999999"},
        account_id=None,
        account_label="me@example.com",
        source="sidecar",
    )
    monkeypatch.setattr("app.services.collectors.gemini_oauth.token_cache", cache)
    collector = GeminiCollector()

    assert await collector.is_configured() is True
    assert await collector._get_current_token() == "ya29.cached"
    assert await collector.is_token_expired() is False
    assert collector.account_label == "me@example.com"
    assert collector.current_input_source == "sidecar"


@pytest.mark.asyncio
async def test_default_gemini_collector_without_a_bundle_is_unconfigured(monkeypatch):
    from app.services.token_cache import TokenCache

    monkeypatch.setattr("app.services.collectors.gemini_oauth.token_cache", TokenCache())
    collector = GeminiCollector()

    assert await collector.is_configured() is False
    # No bundle is "nothing to check", not "expired" (that would force a pointless refresh).
    assert await collector.is_token_expired() is False
    (card,) = await collector._error_handler()
    assert card["error_type"] == "missing_config"


@pytest.mark.asyncio
async def test_default_gemini_collector_refreshes_the_cached_bundle(monkeypatch):
    """An expired sidecar-pushed bundle is refreshed with ITS refresh token (Google doesn't
    rotate it) and the new access token lands back in the cache."""
    from app.services.token_cache import TokenCache

    cache = TokenCache()
    await cache.store("gemini", _expired_gemini_bundle(), account_id=None, source="sidecar")
    for module in (
        "app.services.collectors.gemini_oauth.token_cache",
        "app.services.collectors.oauth_base.token_cache",
    ):
        monkeypatch.setattr(module, cache)
    resp = MagicMock(status_code=200)
    resp.json.return_value = {"access_token": "ya29.fresh", "expires_in": 3600}
    post = AsyncMock(return_value=resp)
    monkeypatch.setattr("app.services.collectors.gemini_oauth.http_request_with_retry", post)
    collector = GeminiCollector()

    assert await collector.is_token_expired() is True
    # An API 401 is what forces the refresh (an expired token is otherwise tried as-is).
    token = await collector._get_valid_token(MagicMock(), force_refresh=True)

    assert token == "ya29.fresh"
    assert post.await_args.kwargs["data"]["refresh_token"] == "1//rt"
    cached = await cache.get_with_metadata("gemini", account_id=None)
    assert cached is not None
    assert cached[0]["oauth_token"] == "ya29.fresh"
    assert cached[0]["refresh_token"] == "1//rt"
    assert await collector.is_token_expired() is False


@pytest.mark.asyncio
async def test_a_failed_gemini_refresh_returns_nothing_not_the_expired_token(monkeypatch):
    from app.services.token_cache import TokenCache

    cache = TokenCache()
    await cache.store("gemini", _expired_gemini_bundle(), account_id=None, source="sidecar")
    for module in (
        "app.services.collectors.gemini_oauth.token_cache",
        "app.services.collectors.oauth_base.token_cache",
    ):
        monkeypatch.setattr(module, cache)
    resp = MagicMock(status_code=400, text="invalid_grant")
    monkeypatch.setattr(
        "app.services.collectors.gemini_oauth.http_request_with_retry",
        AsyncMock(return_value=resp),
    )

    assert await GeminiCollector()._get_valid_token(MagicMock(), force_refresh=True) is None
