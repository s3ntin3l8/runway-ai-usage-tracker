"""Claude Console balances. Console and Claude.ai sessions are independent."""

import asyncio
import math
from typing import Any
from uuid import UUID

import httpx

from app.core.utils import error_card, http_request_with_retry
from app.services.account_identity import is_placeholder_label
from app.services.claude_console import (
    CONSOLE_URL,
    ConsoleAPIError,
    console_headers,
    parse_console_balance,
)
from app.services.claude_verification import is_native_claude_source, verify_collector_cookie
from app.services.collectors.base import BaseCollector
from app.services.credential_provider import credential_provider
from app.services.token_cache import token_cache


async def console_get(client: httpx.AsyncClient, path: str, cookie: str) -> Any:
    try:
        response = await http_request_with_retry(
            client,
            "GET",
            CONSOLE_URL + path,
            headers=console_headers(cookie),
            timeout=10.0,
            retry_on_429=False,
        )
    except httpx.HTTPError as exc:
        raise ConsoleAPIError("Console connection failed", "timeout") from exc
    if response.status_code in (401, 403):
        raise ConsoleAPIError(
            "Console session expired or billing access denied. Replace the Console cookie.",
            "auth_failed",
            403,
        )
    if response.status_code == 429:
        error = ConsoleAPIError("Console rate limited; retrying later", "rate_limited", 429)
        try:
            wait = float(response.headers.get("Retry-After", "300"))
            if math.isfinite(wait):
                error.retry_after = max(300.0, wait)
        except ValueError:
            # Keep the default backoff when Console sends an invalid Retry-After.
            pass
        raise error
    if response.status_code != 200:
        raise ConsoleAPIError("Console billing request failed", "api_error")
    try:
        return response.json()
    except ValueError as exc:
        raise ConsoleAPIError("Invalid Console response", "parse_error") from exc


async def console_organizations(client: httpx.AsyncClient, cookie: str) -> list[dict[str, str]]:
    data = await console_get(client, "/api/organizations", cookie)
    if not isinstance(data, list):
        raise ConsoleAPIError("Invalid Console organization response", "parse_error")
    result = []
    for org in data:
        if not isinstance(org, dict) or "api" not in (org.get("capabilities") or []):
            continue
        try:
            org_id = str(UUID(org.get("uuid") or org.get("id")))
        except (ValueError, TypeError, AttributeError) as exc:
            raise ConsoleAPIError("Invalid Console organization identity", "parse_error") from exc
        result.append({"id": org_id, "name": str(org.get("name") or "API organization")})
    return result


class AnthropicConsoleCollector(BaseCollector):
    PROVIDER_ID = "anthropic_console"
    # A Console account is keyed by its organization id, so the account's label
    # is a name a human chose: it must never file a card elsewhere.
    ACCOUNT_LABEL_IS_DISPLAY_NAME = True
    DEFAULT_WINDOW_TYPE = "rolling"
    COMPLETE_SNAPSHOT = True
    CREDENTIALS_KEYED_BY_ACCOUNT_ID = True
    STRATEGIES = {"web": ("Console billing (web)", "_primary_strategy")}

    def _cookie(self) -> str | None:
        account_id = getattr(self, "credential_account_id", None) or self.account_id or "default"
        metadata = token_cache.current_source_metadata(self.PROVIDER_ID, account_id) or {}
        self.current_input_source = (
            "sidecar" if metadata.get("source_type") in ("cookie", "keychain") else "config"
        )
        return credential_provider.get_provider_session_cookie(
            self.PROVIDER_ID, account_id=account_id
        )

    async def is_configured(self) -> bool:
        return bool(await asyncio.to_thread(self._cookie))

    async def _primary_strategy(self, client: httpx.AsyncClient) -> list[dict[str, Any]]:
        cookie = await asyncio.to_thread(self._cookie)
        if not cookie:
            return []
        try:
            if is_native_claude_source(self.PROVIDER_ID):
                verified = await verify_collector_cookie(self, client, self.PROVIDER_ID, cookie)
                if not verified.organization_id or verified.usage is None:
                    return []
                if verified.account_label and is_placeholder_label(self.account_label):
                    # Console credit is shared by every member of the organization,
                    # so the organization names the account, not the signed-in member.
                    # A name the operator chose is theirs: never overwrite it.
                    #
                    # The label cache is deliberately left alone: it outlives a
                    # source attempt, and the next organization must not inherit
                    # this one's name.
                    self.account_label = verified.account_label
                return [parse_console_balance(verified.usage)]
            org_id = str(UUID(self.account_id or ""))
            data = await console_get(client, f"/api/organizations/{org_id}/prepaid/credits", cookie)
            return [parse_console_balance(data)]
        except ConsoleAPIError as exc:
            self.last_retry_after = exc.retry_after
            return [error_card("Claude Console", "🟠", str(exc), error_type=exc.error_type)]
        except (ValueError, TypeError, AttributeError):
            return [
                error_card(
                    "Claude Console",
                    "🟠",
                    "Invalid Console balance response",
                    error_type="parse_error",
                )
            ]

    async def _fallback_strategies(self) -> list[Any]:
        return []

    async def _error_handler(self) -> list[dict[str, Any]]:
        return [
            error_card(
                "Claude Console",
                "🟠",
                "Configure a Console session cookie",
                error_type="missing_config",
            )
        ]
