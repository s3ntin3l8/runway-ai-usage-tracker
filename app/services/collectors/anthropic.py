"""
Anthropic collector orchestrating OAuth and Web Scraping strategies.

Local CLI/log/statusline scraping has moved to the sidecar; this server-side
collector only handles HTTP-based strategies (api + web).
"""

import logging
from datetime import UTC, datetime
from typing import Any

import httpx

from app.core.date_utils import parse_iso8601_utc
from app.core.utils import IdentityExtractor

# Mixins
from app.services.collectors.anthropic_oauth import AnthropicOAuthMixin
from app.services.collectors.anthropic_web import AnthropicWebMixin
from app.services.token_cache import token_cache

logger = logging.getLogger(__name__)


class AnthropicCollector(
    AnthropicOAuthMixin,
    AnthropicWebMixin,
):
    """
    Orchestrator for Anthropic data collection.
    Inherits from OAuthBaseCollector for core token logic and mixins for strategies.
    """

    PROVIDER_ID = "anthropic"
    # A claude.ai account is keyed by its member's email, so the account's
    # label is a name a human chose: it must never file a card elsewhere.
    ACCOUNT_LABEL_IS_DISPLAY_NAME = True
    COMPLETE_SNAPSHOT = True
    DEFAULT_WINDOW_TYPE = "weekly"  # Free tier; Pro/paid windows are tagged per-card

    STRATEGIES: dict[str, tuple[str, str] | tuple[str, str, dict]] = {
        "oauth": ("OAuth API (api)", "_strategy_oauth_wrap"),
        "web": ("Web API (web)", "_strategy_web_wrap"),
    }

    def __init__(self, account_id: str | None = None, account_label: str | None = None):
        """Initialize orchestrator."""
        super().__init__(
            provider_name="Anthropic",
            account_id=account_id,
            account_label=account_label,
        )

        # Result caching for API calls
        self._cached_api_results = None
        self._last_api_fetch = None

        self._refresh_backoff_seconds = 30
        self._max_refresh_backoff = 21600  # 6 hours max
        self._terminal_failure = False  # Guard for invalid_grant

    async def is_configured(self) -> bool:
        """Check if Anthropic credentials (OAuth or session cookie) are present."""
        if await self._get_current_token():
            return True
        # CLAUDE_CODE_OAUTH_TOKEN is deliberately absent: a `claude setup-token` token is
        # inference-only, so Claude refuses it the usage this collector reads (#724).
        # Web fallback: a session cookie pushed by sidecar or stored in ProviderConfig
        cookie = await token_cache.get_token(
            "anthropic", "cookie_sessionKey", account_id=self.account_id or "default"
        )
        if cookie:
            return True
        return False

    async def _get_current_token(self) -> str | None:
        """Fetch the current access token from the token cache (sidecar push or config)."""
        cache_data = await token_cache.get_with_metadata("anthropic", account_id=self.account_id)
        if cache_data:
            tokens, metadata = cache_data
            token = tokens.get("oauth_token")
            if token:
                # Store source for card labeling
                source = metadata.get("source") or "sidecar"
                self.current_input_source = (
                    "config" if source in ("config", "manual_config") else "sidecar"
                )
                return token
        return None

    def _pinned_bundle_expiry(self) -> float | None:
        """Expiry (epoch seconds) of the pinned source bundle, ``None`` if unpinned/unknown."""
        if not token_cache.is_source_selected("anthropic", self.account_id):
            return None
        tokens = token_cache.current_source_tokens("anthropic", self.account_id or "default")
        return IdentityExtractor.exp_from_tokens(tokens) if tokens else None

    async def is_token_expired(self) -> bool:
        """Check if the pinned source bundle's token is expired.

        Only a pinned bundle's expiry is enforced here; an unpinned cached token is
        tried as-is (a 401 re-reads the cache), same as before the file mode was removed.
        """
        pinned = self._pinned_bundle_expiry()
        return pinned is not None and datetime.now(UTC).timestamp() > pinned

    async def _is_token_expiring_soon(self) -> bool:
        """Check if the pinned bundle's token expires within the proactive refresh threshold."""
        pinned = self._pinned_bundle_expiry()
        if pinned is None:
            return False
        return pinned - datetime.now(UTC).timestamp() < self.TOKEN_REFRESH_THRESHOLD_SECONDS

    def _is_error_result(self, results: list[dict[str, Any]]) -> bool:
        """Anthropic specific error check."""
        if not results:
            return True
        return all(r.get("remaining") == "ERR" for r in results)

    def _fallback_strategies(self) -> list[Any]:
        """Return ordered fallback strategies (HTTP only — local scraping is in the sidecar)."""
        return [
            self._get_claude_via_web_api,
        ]

    async def _primary_strategy(self, client: httpx.AsyncClient) -> list[dict[str, Any]]:
        """Legacy fallback — not used when STRATEGIES is declared.

        The Anthropic collector declares STRATEGIES, so BaseCollector.collect()
        uses the dynamic strategy dispatch path. This method only runs if a user
        disables all strategies via ProviderConfig, in which case returning an
        empty list lets the fallback chain / error handler take over.
        """
        return []

    # ── Individual strategy wrappers (used by dynamic STRATEGIES dispatch) ────

    async def _strategy_web_wrap(self, client: httpx.AsyncClient) -> list[dict[str, Any]]:
        """Dispatch wrapper: Web API via session cookie."""
        return await self._get_claude_via_web_api(client)

    async def _strategy_oauth_wrap(self, client: httpx.AsyncClient) -> list[dict[str, Any]]:
        """Dispatch wrapper: OAuth API (official, token-based)."""
        native = token_cache.current_source_tokens("anthropic", self.account_id or "default")
        if native and native.get("oauth_read_only") == "1":
            from app.services.claude_oauth_verification import collect_native_oauth

            return await collect_native_oauth(self, client)
        token = await self._get_valid_token(client)
        if not token:
            return []
        # Skip OAuth path for session keys — they only work via Web API
        if token.startswith("sk-ant-sid") or "sessionKey=" in token:
            return []
        return await self._get_claude_oauth(client, token)

    def _capture_primary_metadata(self, primary: list[dict[str, Any]]) -> None:
        """
        Extract reset_at per (window_type, model_id) from primary cards so enrichment
        can align its window boundaries to the actual reset times.
        """
        from datetime import datetime

        resets: dict[tuple[str, str | None], datetime] = {}
        for card in primary:
            reset_at = card.get("reset_at")
            if not reset_at:
                continue
            try:
                dt = parse_iso8601_utc(reset_at)
                wt = card.get("window_type", "unknown")
                mid = card.get("model_id")
                resets[(wt, mid)] = dt
            except (ValueError, TypeError):
                continue
        self._window_resets = resets

    async def _error_handler(self) -> list[dict[str, Any]]:
        """Return final error card."""
        from app.core.utils import error_card

        return [
            error_card(
                "Claude (Anthropic)", "🟠", "No authentication found", error_type="missing_config"
            )
        ]

    async def reset(self):
        """Reset terminal failure and backoff state."""
        self._terminal_failure = False
        self._refresh_backoff_seconds = 30
        logger.info(f"Reset Anthropic collector state for account {self.account_id or 'default'}")
