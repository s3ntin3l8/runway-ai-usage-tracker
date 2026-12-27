import json
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock, patch

import httpx
import pytest

from app.services.collectors.chatgpt import ChatGPTCollector


@pytest.fixture
def chatgpt_account_response():
    """Mock response for ChatGPT accounts endpoint."""
    return {
        "accounts": {
            "user-123": {
                "account_user_role": "owner",
                "account_status": "active",
                "entitlements": [{"slug": "plus"}],
            }
        }
    }


@pytest.fixture
def chatgpt_usage_response():
    """Mock response for ChatGPT wham/usage endpoint."""
    return {
        "plan_type": "plus",
        "email": "user@example.com",
        "rate_limit": {
            "primary_window": {
                "used_percent": 25.5,
                "reset_at": int((datetime.now(UTC) + timedelta(hours=3)).timestamp()),
            }
        },
    }


class TestChatGPTCollectorDetailed:
    """Detailed unit tests for ChatGPTCollector's complex logic."""

    @pytest.mark.asyncio
    async def test_auth_priority_env(self, mock_http_client):
        """Priority 1: Environment variable should be used first."""
        collector = ChatGPTCollector()
        with patch.dict("os.environ", {"CHATGPT_OAUTH_TOKEN": "env_token"}):
            auth = await collector._get_auth_data(mock_http_client)
            assert auth["token"] == "env_token"
            assert auth["source"] == "api"
            assert auth["input_source"] == "server"

    @pytest.mark.asyncio
    async def test_auth_priority_ignores_codex_auth_json_on_the_server(
        self, mock_http_client, tmp_path
    ):
        """``~/.codex/auth.json`` is the sidecar's: the server never reads it."""
        codex = tmp_path / ".codex"
        codex.mkdir()
        (codex / "auth.json").write_text(json.dumps({"tokens": {"access_token": "file_token"}}))
        collector = ChatGPTCollector()

        with patch.dict(
            "os.environ",
            {"HOME": str(tmp_path), "RUNWAY_CONFIG_DIR": str(tmp_path / "rw")},
            clear=True,
        ):
            auth = await collector._get_auth_data(mock_http_client)

        assert not auth or auth.get("token") != "file_token"

    @pytest.mark.asyncio
    async def test_auth_priority_3_identity_mismatch_falls_back_to_matching_account(
        self, mock_http_client
    ):
        """Regression: the sidecar can key its push under a different account_id
        than self.account_id (e.g. Codex CLI's internal OpenAI account UUID vs.
        the email LatestUsage durably seeded the collector with). Without the
        cross-account fallback, token_cache.get_with_metadata's own "exact key
        missing -> fall back to 'default'" convenience path would silently
        substitute a stale dashboard-configured cookie (no oauth_token) instead
        — sending every collection cycle down the dead cookie-refresh path.
        """
        from app.services.token_cache import TokenCache

        fresh_cache = TokenCache()
        await fresh_cache.store(
            "chatgpt",
            {"oauth_token": "real-oauth-token", "refresh_token": "r1", "id_token": "idt"},
            account_id="f0ab5b6d-295f-4e9e-9f4e-2ed5a8704363",
            account_label="codex@example.com",
            source="dev-01",
        )
        await fresh_cache.store(
            "chatgpt",
            {"session_cookie": "stale-dead-cookie"},
            account_id="default",
            source="config",
        )

        collector = ChatGPTCollector(account_id="codex@example.com")
        with (
            patch.dict("os.environ", {}, clear=True),
            patch("os.path.exists", return_value=False),
            patch("app.services.collectors.chatgpt_oauth.token_cache", fresh_cache),
        ):
            auth = await collector._get_auth_data(mock_http_client)

        assert auth["token"] == "real-oauth-token"
        assert auth["source"] == "api"
        # The cookie-exchange path must never have been reached.
        mock_http_client.request.assert_not_called()

    @pytest.mark.asyncio
    async def test_auth_priority_3_exact_match_skips_fallback_search(self, mock_http_client):
        """When self.account_id matches exactly, Priority 3 must use that entry
        directly without needing (or triggering) the cross-account search."""
        from app.services.token_cache import TokenCache

        fresh_cache = TokenCache()
        await fresh_cache.store(
            "chatgpt",
            {"oauth_token": "matched-token", "refresh_token": "r1"},
            account_id="codex@example.com",
            source="dev-01",
        )

        collector = ChatGPTCollector(account_id="codex@example.com")
        with (
            patch.dict("os.environ", {}, clear=True),
            patch("os.path.exists", return_value=False),
            patch("app.services.collectors.chatgpt_oauth.token_cache", fresh_cache),
            patch.object(
                fresh_cache, "get_accounts", wraps=fresh_cache.get_accounts
            ) as spy_get_accounts,
        ):
            auth = await collector._get_auth_data(mock_http_client)

        assert auth["token"] == "matched-token"
        spy_get_accounts.assert_not_called()

    @pytest.mark.asyncio
    async def test_auth_priority_3_no_fallback_when_no_oauth_token_anywhere(self, mock_http_client):
        """A genuinely cookie-only setup (no sidecar OAuth token cached under
        ANY account) must still fall through to Priority 4 as before — the
        cross-account search must not fabricate a token that doesn't exist."""
        from app.services.token_cache import TokenCache

        fresh_cache = TokenCache()
        await fresh_cache.store(
            "chatgpt",
            {"session_cookie": "only-a-cookie"},
            account_id="default",
            source="config",
        )

        collector = ChatGPTCollector(account_id="codex@example.com")
        refresh_resp = MagicMock(spec=httpx.Response)
        refresh_resp.status_code = 200
        refresh_resp.headers = {}
        refresh_resp.json.return_value = {"accessToken": "refreshed-via-cookie"}
        mock_http_client.request.return_value = refresh_resp

        with (
            patch.dict("os.environ", {}, clear=True),
            patch("os.path.exists", return_value=False),
            patch("app.services.collectors.chatgpt_oauth.token_cache", fresh_cache),
        ):
            auth = await collector._get_auth_data(mock_http_client)

        assert auth["token"] == "refreshed-via-cookie"
        assert auth["source"] == "web"
        mock_http_client.request.assert_called_once()
        call = mock_http_client.request.call_args
        assert "api/auth/session" in str(call)
        assert "__Secure-next-auth.session-token=only-a-cookie" in call.kwargs["headers"]["Cookie"]

    @pytest.mark.asyncio
    async def test_token_refresh_caching(self, mock_http_client):
        """A bearer exchanged for the session cookie is reused, not exchanged again."""
        from app.services.token_cache import TokenCache

        fresh_cache = TokenCache()
        await fresh_cache.store(
            "chatgpt", {"session_cookie": "a-cookie"}, account_id="default", source="config"
        )
        mock_resp = MagicMock(spec=httpx.Response)
        mock_resp.status_code = 200
        mock_resp.headers = {}
        mock_resp.json.return_value = {"accessToken": "t1"}
        mock_http_client.request.return_value = mock_resp
        collector = ChatGPTCollector()

        with (
            patch.dict("os.environ", {}, clear=True),
            patch("app.services.collectors.chatgpt_oauth.token_cache", fresh_cache),
        ):
            auth1 = await collector._get_auth_data(mock_http_client)
            auth2 = await collector._get_auth_data(mock_http_client)

        assert auth1["token"] == auth2["token"] == "t1"
        assert auth2["source"] == "web"
        mock_http_client.request.assert_called_once()

    @pytest.mark.asyncio
    async def test_tier_detection_plus(self, mock_http_client, chatgpt_usage_response):
        """Verify 'PLUS' tier detection from unified usage data."""
        collector = ChatGPTCollector()

        usage_resp = MagicMock(spec=httpx.Response)
        usage_resp.status_code = 200
        usage_resp.headers = {}
        usage_resp.json.return_value = chatgpt_usage_response  # contains "plus"

        mock_http_client.request.side_effect = [usage_resp]

        # Isolation
        with patch.dict("os.environ", {"CHATGPT_OAUTH_TOKEN": "token"}):
            results = await collector.collect(mock_http_client)

            # Consolidated into a single usage card
            assert len(results) == 1
            assert results[0]["service_name"] == "ChatGPT"
            assert results[0].get("variant") == "Codex"
            assert "PLUS" in results[0]["detail"]

    @pytest.mark.asyncio
    async def test_tier_detection_free(self, mock_http_client, chatgpt_usage_response):
        """Verify 'FREE' tier detection from unified usage data."""
        collector = ChatGPTCollector()

        # Modify fixture to be free for this specific test
        free_usage = chatgpt_usage_response.copy()
        free_usage["plan_type"] = "free"

        usage_resp = MagicMock(spec=httpx.Response)
        usage_resp.status_code = 200
        usage_resp.headers = {}
        usage_resp.json.return_value = free_usage

        mock_http_client.request.side_effect = [usage_resp]

        with patch.dict("os.environ", {"CHATGPT_OAUTH_TOKEN": "token"}):
            results = await collector.collect(mock_http_client)
            assert len(results) == 1
            assert "FREE" in results[0]["detail"]

    @pytest.mark.asyncio
    async def test_tier_extraction_from_usage_on_account_fail(
        self, mock_http_client, chatgpt_usage_response
    ):
        """Verify tier is extracted correctly from single usage call."""
        collector = ChatGPTCollector()

        # Mock usage success with "plus" tier
        usage_resp = MagicMock(spec=httpx.Response)
        usage_resp.status_code = 200
        usage_resp.headers = {}
        usage_resp.json.return_value = chatgpt_usage_response

        # Now only 1 call is needed
        mock_http_client.request.side_effect = [usage_resp]

        with patch.dict("os.environ", {"CHATGPT_OAUTH_TOKEN": "token"}):
            results = await collector.collect(mock_http_client)

            # Should have the Codex card with PLUS tier
            assert any(r.get("variant") == "Codex" for r in results)
            codex_card = next(r for r in results if r.get("variant") == "Codex")
            assert codex_card["tier"] == "plus"

    @pytest.mark.asyncio
    async def test_codex_plus_emits_session_and_weekly_windows(self, mock_http_client):
        """Regression for the real Codex Plus payload: primary_window (5h session)
        and secondary_window (7d weekly) must both surface as cards, distinguished
        by window_type, instead of only the primary window under a hardcoded
        "monthly" label."""
        collector = ChatGPTCollector()

        usage_data = {
            "plan_type": "plus",
            "email": "s3ntin3l8@gmail.com",
            "rate_limit": {
                "allowed": True,
                "limit_reached": False,
                "primary_window": {
                    "used_percent": 3,
                    "limit_window_seconds": 18000,
                    "reset_after_seconds": 13911,
                    "reset_at": 1788963175,
                },
                "secondary_window": {
                    "used_percent": 0,
                    "limit_window_seconds": 604800,
                    "reset_after_seconds": 600711,
                    "reset_at": 1789549975,
                },
            },
        }

        usage_resp = MagicMock(spec=httpx.Response)
        usage_resp.status_code = 200
        usage_resp.headers = {}
        usage_resp.json.return_value = usage_data
        mock_http_client.request.side_effect = [usage_resp]

        with patch.dict("os.environ", {"CHATGPT_OAUTH_TOKEN": "token"}):
            results = await collector.collect(mock_http_client)

        assert len(results) == 2
        by_window = {r["window_type"]: r for r in results}
        assert set(by_window) == {"session", "weekly"}

        session_card = by_window["session"]
        assert session_card["variant"] == "Codex"
        assert session_card["tier"] == "plus"
        assert session_card["used_value"] == 3.0
        assert session_card["pct_used"] == 3.0
        assert session_card["reset_at"] == datetime.fromtimestamp(1788963175, tz=UTC).isoformat()

        weekly_card = by_window["weekly"]
        assert weekly_card["variant"] == "Codex"
        assert weekly_card["tier"] == "plus"
        # A fresh weekly allowance (0% used) must still render, not be hidden.
        assert weekly_card["used_value"] == 0.0
        assert weekly_card["pct_used"] == 0.0
        assert weekly_card["reset_at"] == datetime.fromtimestamp(1789549975, tz=UTC).isoformat()

    @pytest.mark.asyncio
    async def test_codex_free_emits_single_monthly_window(
        self, mock_http_client, chatgpt_usage_response
    ):
        """Free/Go-shaped payloads (no secondary_window, no limit_window_seconds)
        keep emitting exactly one card, classified "monthly" as before."""
        collector = ChatGPTCollector()

        usage_resp = MagicMock(spec=httpx.Response)
        usage_resp.status_code = 200
        usage_resp.headers = {}
        usage_resp.json.return_value = chatgpt_usage_response
        mock_http_client.request.side_effect = [usage_resp]

        with patch.dict("os.environ", {"CHATGPT_OAUTH_TOKEN": "token"}):
            results = await collector.collect(mock_http_client)

        assert len(results) == 1
        assert results[0]["window_type"] == "monthly"

    @pytest.mark.parametrize(
        "seconds,expected",
        [
            (18000, "session"),
            (604800, "weekly"),
            (86400, "daily"),
            (2592000, "monthly"),
            (None, "monthly"),
        ],
    )
    def test_classify_window_seconds(self, seconds, expected):
        """Direct unit coverage of the limit_window_seconds -> window_type map."""
        from app.services.collectors.chatgpt_web import _classify_window_seconds

        assert _classify_window_seconds(seconds) == expected

    @pytest.mark.asyncio
    async def test_user_agent_on_auth_refresh(self, mock_http_client):
        """Check that a Chrome-like User-Agent is used for auth session refresh."""
        collector = ChatGPTCollector()

        mock_resp = MagicMock(spec=httpx.Response)
        mock_resp.status_code = 200
        mock_resp.headers = {}
        mock_resp.json.return_value = {"accessToken": "new_token"}
        mock_http_client.request.return_value = mock_resp

        await collector._refresh_access_token(mock_http_client, "some_cookie")

        # http_request_with_retry uses request()
        headers = mock_http_client.request.call_args.kwargs["headers"]
        assert "Mozilla/5.0" in headers["User-Agent"]
        assert "Chrome" in headers["User-Agent"]
