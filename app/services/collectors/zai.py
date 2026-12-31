"""
zAI collector for quota limits.

Uses API key (ZAI_API_KEY) to fetch quota limits (tokens/time) from:
- api.z.ai (global, default)
- open.bigmodel.cn (China, fallback)

Reference: CodexBar only uses quota endpoint, no balance.

Token sources (fallback order):
1. Config token (UI-set via provider_id="zai")
2. Environment variable ZAI_API_KEY

Environment overrides:
- ZAI_API_HOST: Override host (e.g., "open.bigmodel.cn" for China)
- ZAI_QUOTA_URL: Override full quota URL
"""

import asyncio
import logging
from datetime import UTC, datetime
from typing import Any

import httpx

from app.core.config import settings
from app.core.utils import HealthCalculator, error_card, human_delta
from app.services.collectors.base import BaseCollector
from app.services.credentials.provider import credential_provider

logger = logging.getLogger(__name__)


class _KeyRejectedError(Exception):
    """An endpoint answered and refused the API key."""


class ZaiCollector(BaseCollector):
    """Collector for zAI (Zhipu AI/GLM) quota limits."""

    PROVIDER_ID = "zai"
    COMPLETE_SNAPSHOT = True
    DEFAULT_WINDOW_TYPE = "monthly"

    MILLISECOND_TIMESTAMP_THRESHOLD = 1_000_000_000_000

    QUOTA_PATH = "api/monitor/usage/quota/limit"

    DEFAULT_ENDPOINTS = [
        "https://api.z.ai/api/monitor/usage/quota/limit",
        "https://open.bigmodel.cn/api/monitor/usage/quota/limit",
    ]

    def __init__(self, account_id: str | None = None, account_label: str | None = None):
        super().__init__(account_id=account_id, account_label=account_label)
        # True when every endpoint of the last fetch refused the key.
        self._key_rejected = False

    async def _get_api_key(self) -> str | None:
        """DB (UI-set via provider_id='zai') → env var."""
        account_id = getattr(self, "credential_account_id", None) or self.account_id or "default"
        db_key = await asyncio.to_thread(
            credential_provider.get_provider_api_key, "zai", account_id=account_id
        )
        if db_key:
            self.current_input_source = "config"
            return db_key
        from app.services.token_cache import token_cache

        cache_data = await token_cache.get_with_metadata("zai", account_id=account_id)
        if cache_data:
            tokens, metadata = cache_data
            source = metadata.get("source") or "sidecar"
            self.current_input_source = (
                "config" if source in ("config", "manual_config") else "sidecar"
            )
            cached_key = tokens.get("api_key") or tokens.get("oauth_token")
            if cached_key:
                return cached_key
        key = (settings.ZAI_API_KEY or None) if account_id == "default" else None
        if key:
            self.current_input_source = "server"
        return key

    async def _get_current_key(self) -> str | None:
        """Async version of _get_api_key that handles cache metadata."""
        return await self._get_api_key()

    async def is_configured(self) -> bool:
        """Check if zAI API key is present."""
        return self._is_valid_credential(await self._get_current_key())

    def _get_quota_endpoints(self) -> list[str]:
        """Resolve quota endpoints with env overrides."""
        env_host = settings.ZAI_API_HOST or None
        env_url = settings.ZAI_QUOTA_URL or None

        if env_url:
            return [env_url]

        if env_host:
            if not env_host.startswith(("http://", "https://")):
                env_host = f"https://{env_host}"
            return [f"{env_host.rstrip('/')}/{self.QUOTA_PATH}"]

        return self.DEFAULT_ENDPOINTS

    def _fallback_strategies(self) -> list[Any]:
        return []

    async def _primary_strategy(self, client: httpx.AsyncClient) -> list[dict[str, Any]]:
        """Collect quota limits."""
        key = await self._get_current_key()
        if not key or key.lower() == "zai":
            return []

        endpoints = self._get_quota_endpoints()
        quota_cards = await self._fetch_quota(client, key, endpoints)
        return quota_cards if quota_cards else []

    async def _error_handler(self) -> list[dict[str, Any]]:
        """Return error card when all collection fails."""
        key = await self._get_current_key()
        if not key or key.lower() == "zai":
            return [error_card("zAI", "🌐", "No API key configured", error_type="missing_config")]
        if self._key_rejected:
            return [error_card("zAI", "🌐", "API key rejected", error_type="auth_failed")]
        return [error_card("zAI", "🌐", "API unavailable", error_type="api_error")]

    def _info_card(self, remaining: str, detail: str) -> dict[str, Any]:
        """Build an info card when no quota data is available."""
        return {
            "service_name": "zAI",
            "icon": "🌐",
            "remaining": remaining,
            "unit": "quota",
            "reset": "—",
            "health": "good",
            "pace": "N/A",
            "detail": detail,
            "data_source": self.DATA_SOURCE_API,
            "input_source": getattr(self, "current_input_source", "unknown"),
            "is_unlimited": False,
            "unit_type": "unknown",
        }

    async def _fetch_quota(
        self, client: httpx.AsyncClient, key: str, endpoints: list[str]
    ) -> list[dict[str, Any]] | None:
        """Fetch quota limits trying multiple endpoints."""
        self._key_rejected = False
        rejections = 0
        for endpoint in endpoints:
            try:
                result = await self._fetch_quota_from_endpoint(client, key, endpoint)
                if result:
                    return result
            except _KeyRejectedError:
                rejections += 1
            except Exception as e:
                logger.debug(f"zAI quota endpoint {endpoint} failed: {e}")
                continue
        # A key belongs to one region, so the other one refusing it during an
        # outage says nothing about the key: all endpoints must have refused.
        self._key_rejected = bool(endpoints) and rejections == len(endpoints)
        return None

    async def _fetch_quota_from_endpoint(
        self, client: httpx.AsyncClient, key: str, endpoint: str
    ) -> list[dict[str, Any]] | None:
        """Fetch quota from a specific endpoint."""
        resp = await client.get(
            endpoint,
            headers={"Authorization": f"Bearer {key}", "Accept": "application/json"},
            timeout=10.0,
        )

        if resp.status_code in (401, 403):
            raise _KeyRejectedError
        if resp.status_code != 200:
            logger.debug(f"zAI quota fetch failed at {endpoint}: HTTP {resp.status_code}")
            return None

        data = resp.json()

        code = data.get("code", 0)
        success = data.get("success", False)
        if code in (401, 403):
            raise _KeyRejectedError
        if not (success and code == 200):
            logger.debug(
                f"zAI quota response invalid at {endpoint}: code={code}, success={success}"
            )
            return None

        plan_data = data.get("data", {})
        plan_name = (
            plan_data.get("planName") or plan_data.get("plan") or plan_data.get("packageName")
        )
        limits = plan_data.get("limits", [])

        if not limits:
            if plan_name:
                return [self._info_card("No active plan", f"Plan: {plan_name}")]
            return [self._info_card("No active plan", "No quota limits available")]

        cards = []
        for limit in limits:
            card = self._parse_limit(limit, plan_name or "Unknown")
            if card:
                cards.append(card)

        return cards if cards else None

    def _parse_limit(self, limit: dict[str, Any], plan_name: str) -> dict[str, Any] | None:
        """Parse a single limit entry into a card."""
        limit_type = limit.get("type", "")

        limit_val = limit.get("usage", 0)
        used_val = limit.get("currentValue", 0)
        remaining_val = limit.get("remaining")

        if remaining_val is not None:
            remaining = remaining_val
        else:
            remaining = max(0, limit_val - used_val) if limit_val else 0

        pct_used = (used_val / limit_val * 100) if limit_val > 0 else 0
        reset_ts = limit.get("nextResetTime")

        unit_val = limit.get("number", 0)
        unit_type = limit.get("unit", 0)

        window_str = self._format_window(unit_type, unit_val)

        if limit_type == "TOKENS_LIMIT":
            variant = "Tokens"
            remaining_str = f"{remaining:,}" if remaining else "0"
            unit = f"{limit_val:,}" if limit_val else "0"
            detail = f"{used_val:,} used · {plan_name}"
            unit_type_str = "tokens"
        elif limit_type == "TIME_LIMIT":
            variant = "Time"
            remaining_str = f"{remaining}" if remaining is not None else "0"
            unit = f"{limit_val} min" if limit_val else "0 min"
            detail = f"{used_val} min used · {plan_name}"
            unit_type_str = "minutes"
        else:
            variant = limit_type
            remaining_str = f"{remaining}" if remaining is not None else "0"
            unit = f"{limit_val}" if limit_val else "0"
            detail = f"{used_val} used · {plan_name}"
            unit_type_str = "generic"

        reset_str = "Manual"
        reset_at = None
        if reset_ts:
            try:
                if reset_ts > self.MILLISECOND_TIMESTAMP_THRESHOLD:
                    reset_ts = reset_ts / 1000
                reset_dt = datetime.fromtimestamp(reset_ts, tz=UTC)
                reset_str = human_delta(reset_dt)
                reset_at = reset_dt.isoformat()
            except (ValueError, OSError, OverflowError):
                reset_str = "Unknown"

        health = HealthCalculator.from_percentage(pct_used)
        pace = "Stable" if health == "good" else "High" if health == "warning" else "Critical"

        return {
            "service_name": "zAI",
            "variant": variant,
            "icon": "🌐",
            "remaining": remaining_str,
            "unit": unit,
            "reset": reset_str,
            "health": health,
            "pace": pace,
            "detail": detail,
            "used_value": float(used_val),
            "limit_value": float(limit_val),
            "is_unlimited": False,
            "unit_type": unit_type_str,
            "reset_at": reset_at,
            "window": window_str,
            "data_source": self.DATA_SOURCE_API,
            "input_source": getattr(self, "current_input_source", "unknown"),
            "updated_at": datetime.now(UTC).isoformat(),
        }

    def _format_window(self, unit: int, number: int) -> str | None:
        """Format window duration from unit + number."""
        if not number:
            return None

        unit_map = {
            1: ("day", "days"),
            3: ("hour", "hours"),
            5: ("minute", "minutes"),
            6: ("week", "weeks"),
        }
        singular, plural = unit_map.get(unit, ("unit", "units"))
        label = singular if number == 1 else plural

        return f"{number} {label}"
