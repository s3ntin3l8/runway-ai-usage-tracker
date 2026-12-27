"""
Ollama Cloud quota collector.

Collection Strategies:
1. ``api`` (PRIMARY, when an API key is available):
   - Bearer `Authorization: Bearer <key>` against
     `GET https://ollama.com/api/balance`.
   - Returns the included allowance — the plan's credit for the current
     period (``balance_usd`` left of ``allowance_usd``, plus the period the
     allowance refills on). That is the quota the web dashboard renders as
     "Free usage 0% used · refills in 3 weeks". Cleaner than the HTML scrape
     and unaffected by WorkOS redesign churn.
   - `GET /api/usage` is only used as a fallback for deployments that do not
     serve `/api/balance`, and only for its legacy monthly-limit shape
     (``limits.monthly.usage``). Its spend report is deliberately ignored:
     usage comes from the CLI sidecar, so a spend card would only duplicate
     it (and read as "$0.00" whenever the CLI week was quiet).

2. ``web`` (FALLBACK, when only a session cookie is available):
   - Scrape `https://ollama.com/settings`.
   - Parses WorkOS "Included usage" meters and pre-rename "Cloud Usage"
     blocks for window quotas; falls back to legacy labeled blocks
     ("Session usage", "Hourly usage", "Weekly usage").
   - Extracts plan name and account email.
"""

import asyncio
import html as html_lib
import logging
import math
import re
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from app.core.config import settings
from app.core.date_utils import parse_iso8601_utc
from app.core.utils import (
    HealthCalculator,
    PaceCalculator,
    error_card,
    http_request_with_retry,
    human_delta,
    scrub_log,
)
from app.services.collectors.base import BaseCollector, normalize_account_id
from app.services.credential_provider import credential_provider
from app.services.token_cache import token_cache

logger = logging.getLogger(__name__)


# Monthly included allowance (USD) -> plan tier, from https://ollama.com/pricing
# (checked 2026-11-09). Any allowance below the Pro amount is the free plan;
# an amount that matches nothing keeps the generic "cloud" tier.
_FREE_ALLOWANCE_MAX_USD = 10.0
_PLAN_ALLOWANCE_USD: dict[float, str] = {60.0: "pro", 300.0: "max", 1000.0: "team"}


def _tier_from_allowance(allowance: float) -> str:
    for amount, tier in _PLAN_ALLOWANCE_USD.items():
        if math.isclose(allowance, amount, abs_tol=0.005):
            return tier
    if 0 < allowance <= _FREE_ALLOWANCE_MAX_USD:
        return "free"
    return "cloud"


def _to_float(value: Any) -> float | None:
    """Parse an upstream number, rejecting NaN, infinity and non-numeric input."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return number


class OllamaCollector(BaseCollector):
    PROVIDER_ID = "ollama"
    COMPLETE_SNAPSHOT = True
    DEFAULT_WINDOW_TYPE = "session"

    STRATEGIES: dict[str, tuple[str, str] | tuple[str, str, dict]] = {
        "api": ("Ollama API key", "_get_ollama_api"),
        "web": ("Web session (scrape)", "_get_ollama_web"),
    }

    RECOGNIZED_COOKIE_NAMES = (
        "session",
        "ollama_session",
        "__Host-ollama_session",
        "__Secure-session",
        "__Secure-next-auth.session-token",
        "next-auth.session-token",
        "access-token",
    )

    # Pre-compiled regex patterns for performance
    RE_PLAN_NAME = re.compile(
        r"(?:Cloud Usage|Included usage)\s*</span>\s*<span[^>]*>([^<]+)</span\s*>"
    )
    RE_PLAN_NAME_FALLBACK = re.compile(r"<span[^>]*capitalize[^>]*>([^<]+)</span\s*>")
    RE_FREE_MODELS_BLOCK = re.compile(
        r'id="free-plan-models"[^>]*>(.*?)</div\s*>', re.IGNORECASE | re.DOTALL
    )
    RE_LIBRARY_LINK = re.compile(r'<a[^>]*href="/library/[^"]*"[^>]*>([^<]+)</a\s*>')
    RE_EMAIL = re.compile(r'id="header-email"[^>]*>([^<]+)<')
    RE_PERCENT_USED = re.compile(r"([0-9]+(?:\.[0-9]+)?)\s*%\s*used", re.IGNORECASE)
    RE_PERCENT_REMAINING = re.compile(r"([0-9]+(?:\.[0-9]+)?)\s*%\s*remaining", re.IGNORECASE)
    RE_WIDTH = re.compile(r"width:\s*([0-9]+(?:\.[0-9]+)?)%", re.IGNORECASE)
    RE_DATA_TIME = re.compile(r'data-time="([^"]+)"')
    # WorkOS redesign: usage lives in <div data-usage-track aria-label="Free usage 0% used">
    RE_USAGE_TRACK_TAG = re.compile(r"<[^>]*\bdata-usage-track\b[^>]*>", re.IGNORECASE)
    RE_ARIA_LABEL = re.compile(r'aria-label="([^"]+)"', re.IGNORECASE)

    # Meter label → window_type. Strong keywords win outright; labels with no
    # keyword fall back to the reset horizon.
    WINDOW_TYPE_KEYWORDS = (
        ("hourly", "session"),
        ("session", "session"),
        ("weekly", "weekly"),
        ("daily", "daily"),
        ("monthly", "monthly"),
    )
    # Vague plan-name keywords only apply when no concrete reset is available.
    WINDOW_TYPE_WEAK_KEYWORDS = (("free", "monthly"),)

    # The redesigned, signed-in "Usage" page loads its figures through a script
    # (`data-usage-async`) and shows the free-usage model list in
    # `#free-plan-models`, but carries no allowance meter, plan badge or email.
    RE_USAGE_PAGE = re.compile(r"data-usage-async|id=[\"']free-plan-models[\"']", re.IGNORECASE)

    # The account's sign-in email, as the profile page shows it. The usage page
    # no longer carries `header-email`, and its nav shows the email only in
    # class-based elements, so identity is read from the profile page's ids.
    PROFILE_URL = "https://ollama.com/settings/profile"
    RE_PROFILE_EMAIL = re.compile(
        r"id=[\"']email-content[\"'][^>]*>\s*([^<\s]+@[^<\s]+)\s*<", re.IGNORECASE
    )
    RE_PROFILE_EMAIL_INPUT = re.compile(
        r"<input\b[^>]*\bid=[\"']email-input[\"'][^>]*>", re.IGNORECASE
    )
    # `value=` as its own attribute: `\b` would also match `data-value=`.
    RE_VALUE_ATTR = re.compile(r"(?:^|\s)value=[\"']([^\"']+)[\"']", re.IGNORECASE)

    # Patterns for detecting logged-out state (case-insensitive)
    RE_SIGN_IN_HEADING = re.compile(r"sign in to ollama|log in to ollama", re.IGNORECASE)
    RE_AUTH_FORM = re.compile(
        r"<form.*(type=[\"']email[\"']|name=[\"']email[\"']|type=[\"']password[\"']|name=[\"']password[\"'])",
        re.IGNORECASE | re.DOTALL,
    )

    # Detect Ollama API Key patterns (not suitable for web scraping)
    # 1. sk- prefix (standard API key format)
    # 2. 32hex.20+alpha format (observed in cloud tokens)
    RE_API_KEY_PATTERN = re.compile(
        r"^(?:sk-[a-zA-Z0-9]{20,}|(?:[a-fA-F0-9]{32}\.[a-zA-Z0-9]{20,}))$"
    )

    # Magic numbers
    WINDOW_PLAN = 400
    WINDOW_USAGE = 800
    TIMEOUT_SECONDS = 15
    # The identity lookup is side information next to a quota collection: bounded
    # well below TIMEOUT_SECONDS so a slow profile page cannot hold the card back.
    IDENTITY_TIMEOUT_SECONDS = 5

    # Upstream endpoints. `/api/balance` carries the quota; `/api/usage` is a
    # spend report and only used as a fallback for the legacy limit shape.
    BALANCE_URL = "https://ollama.com/api/balance"
    # The signed-in dashboard renders the credits balance and the month's usage
    # server-side (the settings page loads its figures client-side).
    DASHBOARD_URL = "https://ollama.com/dashboard"
    USAGE_URL = "https://ollama.com/api/usage"

    # Error handling
    ERROR_TYPE_MAP = {
        "invalid_api_key": "auth_failed",  # pragma: allowlist secret
        "not_logged_in": "auth_required",
        "missing_data": "parse_error",
        "usage_not_on_page": "missing_config",
        "invalid_credential_type": "invalid_config",
    }
    ERROR_MESSAGES = {
        "invalid_api_key": "Ollama API key was rejected. Check or replace the key in provider settings.",  # pragma: allowlist secret
        "not_logged_in": "Not logged in. Please log in at ollama.com",
        "missing_data": "Could not parse usage data",
        # Error-card detail is cut at 40 characters: keep this short and put the
        # reason (neither page shows a figure) in the docs.
        "usage_not_on_page": "No usage figure on ollama.com pages",
        "invalid_credential_type": "API Key detected. Quota tracking requires a Session Cookie (ollama_session).",
    }

    # Pre-compiled regex for cookie validation
    RE_COOKIE_PATTERN = re.compile(
        r"(" + "|".join(RECOGNIZED_COOKIE_NAMES) + r")(?:\.|\=)", re.IGNORECASE
    )

    # Static HTTP headers (Cookie is injected per-request)
    STATIC_HEADERS = {
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/133.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7",
        "Accept-Language": "en-US,en;q=0.9",
        "Cache-Control": "max-age=0",
        "Referer": "https://ollama.com",
        "Sec-Ch-Ua": '"Not(A:Bar";v="99", "Google Chrome";v="133", "Chromium";v="133"',
        "Sec-Ch-Ua-Mobile": "?0",
        "Sec-Ch-Ua-Platform": '"macOS"',
        "Sec-Fetch-Dest": "document",
        "Sec-Fetch-Mode": "navigate",
        "Sec-Fetch-Site": "same-origin",
        "Sec-Fetch-User": "?1",
        "Upgrade-Insecure-Requests": "1",
    }

    def __init__(
        self,
        account_id: str | None = None,
        account_label: str | None = None,
        credential_account_id: str | None = None,
    ):
        super().__init__(account_id=account_id, account_label=account_label)
        self.credential_account_id = credential_account_id or account_id or "default"
        self.target_url = "https://ollama.com/settings"
        self.labels = ["Session usage", "Hourly usage", "Weekly usage"]
        self._last_error_reason: str = "unknown"
        self.current_input_source: str = "server"
        self._no_monthly_cap = False
        # Whether an API key is configured, resolved by the web strategy itself so
        # it does not depend on which strategy ran first: advice to "add an API
        # key" would be wrong for an account that has one.
        self._api_key_configured = False

    def _is_error_result(self, results: list[dict[str, Any]]) -> bool:
        """Treat an API-confirmed no-cap response as a successful empty result."""
        if self._no_monthly_cap and not results:
            return False
        return super()._is_error_result(results)

    @property
    def successful_empty_result(self) -> bool:
        """The API can confirm an account has no monthly cap and no usage cards."""
        return self._no_monthly_cap

    async def collect(self, client: httpx.AsyncClient) -> list[dict[str, Any]]:
        """Clear per-collection state before trying the configured strategies."""
        self._no_monthly_cap = False
        self._api_key_configured = False
        return await super().collect(client)

    async def is_configured(self) -> bool:
        """Ollama is configured when either an API key or a session cookie is cached."""
        if await asyncio.to_thread(
            credential_provider.get_provider_api_key,
            "ollama",
            account_id=self.credential_account_id,
        ):
            return True
        if self.credential_account_id == "default" and settings.OLLAMA_API_KEY:
            return True
        tokens = await token_cache.get("ollama", account_id=self.credential_account_id)
        if tokens and tokens.get("api_key"):
            return True
        return self._is_valid_credential(await self._get_cookie_header())

    async def reset(self):
        """Reset collector state between collection runs."""
        self._last_error_reason = "unknown"
        self._no_monthly_cap = False
        self._api_key_configured = False

    def _set_error_reason(self, reason: str) -> None:
        """Keep the most specific auth diagnosis across API and web fallback."""
        priority = {
            "unknown": 0,
            "missing_data": 1,
            "usage_not_on_page": 2,
            "not_logged_in": 3,
            "invalid_credential_type": 4,
            "invalid_api_key": 5,
        }
        if priority.get(reason, 0) >= priority.get(self._last_error_reason, 0):
            self._last_error_reason = reason

    def _wrap_cookie(self, token: str) -> str:
        """Turn a bare cookie value into a usable Cookie header.

        The WorkOS migration serves the same value under both `session` and
        `__Secure-session`; only the latter is accepted. A value without a
        recognized cookie name is therefore emitted under both names.
        """
        if self.RE_COOKIE_PATTERN.search(token):
            return token
        # Any `;` means a multi-pair Cookie header (possibly with nameless
        # pairs like `a=1; flag`) — never a bare value, so never wrap it.
        if ";" in token:
            return token
        return f"session={token}; __Secure-session={token}"

    async def _get_api_key(self) -> str | None:
        """Resolve config, sidecar, then server environment credentials."""
        self.current_input_source = "unknown"
        key = await asyncio.to_thread(
            credential_provider.get_provider_api_key,
            "ollama",
            account_id=self.credential_account_id,
        )
        if key:
            self.current_input_source = "config"
            return key.strip()
        cached = await token_cache.get_with_metadata(
            "ollama", account_id=self.credential_account_id
        )
        if cached and cached[0].get("api_key"):
            self.current_input_source = (
                "config" if cached[1].get("source") in ("config", "manual_config") else "sidecar"
            )
            return cached[0]["api_key"].strip()
        if self.credential_account_id == "default" and settings.OLLAMA_API_KEY:
            self.current_input_source = "server"
            return settings.OLLAMA_API_KEY.strip()
        return None

    async def _has_api_key(self) -> bool:
        """Whether an API key is configured, without disturbing ``current_input_source``.

        ``_get_api_key`` records where the key came from; the web strategy has
        already recorded the cookie's origin and must keep it.
        """
        source = self.current_input_source
        try:
            return bool(await self._get_api_key())
        finally:
            self.current_input_source = source

    async def _get_cookie_header(self) -> str | None:
        """Combine session cookies (including chunked ones) into a header string."""
        # 1. DB-stored session cookie (manual override set via settings UI)
        self.current_input_source = "unknown"
        db_token = await asyncio.to_thread(
            credential_provider.get_provider_session_cookie,
            "ollama",
            account_id=self.credential_account_id,
        )
        if db_token:
            self.current_input_source = "config"
            return self._wrap_cookie(db_token.strip())

        # 2. Sidecar-pushed cookie via token cache (browser scraping moved to sidecar)
        # Sidecar rules store under `cookie_session`; settings UI uses `session_cookie`.
        cached = await token_cache.get_with_metadata(
            "ollama", account_id=self.credential_account_id
        )
        tokens = cached[0] if cached else None
        cookie = (tokens.get("session_cookie") or tokens.get("cookie_session")) if tokens else None
        if cookie:
            source = cached[1].get("source") if cached else None
            self.current_input_source = (
                "config" if source in ("config", "manual_config") else "sidecar"
            )
            return self._wrap_cookie(cookie.strip())

        # 3. Server environment is the default-account fallback.
        env_token = settings.OLLAMA_SESSION_TOKEN
        if env_token and self.credential_account_id == "default":
            self.current_input_source = "server"
            return self._wrap_cookie(env_token.strip())

        return None

    def _looks_signed_out(self, html: str) -> bool:
        """Check if the HTML indicates the user is not logged in."""
        if self.RE_SIGN_IN_HEADING.search(html):
            return True

        if self.RE_AUTH_FORM.search(html):
            auth_routes = ["/api/auth/signin", "/auth/signin", "/signin", "/login"]
            if any(route in html for route in auth_routes):
                return True

        return False

    def _validate_cookie_header(self, header: str | None) -> bool:
        """Validate that cookie header contains a recognized session cookie name."""
        if not header:
            return False

        # Check every pair's value: a wrapped bare token ("session=<value>") must
        # still trip the API-key guard, not just a bare value.
        for part in header.split(";"):
            name, _, value = part.strip().partition("=")
            candidate = value or name
            if self.RE_API_KEY_PATTERN.match(candidate):
                logger.debug("Ollama: API key format detected instead of session cookie")
                self._set_error_reason("invalid_credential_type")
                return False

        return self.RE_COOKIE_PATTERN.search(header) is not None

    async def _primary_strategy(self, client: httpx.AsyncClient) -> list[dict[str, Any]]:
        """API key path is preferred when available — cleaner than HTML scrape
        and unaffected by WorkOS redesign churn."""
        return await self._get_ollama_api(client)

    def _fallback_strategies(self) -> list[Any]:
        """Cookie scrape is the fallback when no API key is configured."""
        return []

    async def _get_ollama_api(self, client: httpx.AsyncClient) -> list[dict[str, Any]]:
        """Bearer-token path: GET https://ollama.com/api/balance."""
        api_key = await self._get_api_key()
        if not api_key:
            return []  # No API key — base collector falls through to ``web``.
        cards = await self._fetch_ollama_api(client, api_key)
        if not cards and not self._no_monthly_cap:
            # The web fallback cannot report this path's allowance card.
            self._request_failed = True
        return cards

    async def _fetch_ollama_api(
        self, client: httpx.AsyncClient, api_key: str
    ) -> list[dict[str, Any]]:
        """The requests behind ``_get_ollama_api``."""
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Accept": "application/json",
            "User-Agent": "runway-ai-usage-tracker/1.0",
        }
        try:
            resp = await http_request_with_retry(
                client,
                "GET",
                self.BALANCE_URL,
                headers=headers,
                timeout=self.TIMEOUT_SECONDS,
                follow_redirects=True,
            )
        except httpx.TimeoutException as exc:
            logger.warning("Ollama balance fetch timed out: %s", scrub_log(str(exc)))
            return []
        except Exception as exc:
            logger.warning("Ollama balance fetch failed: %s", scrub_log(str(exc)))
            return []
        if resp.status_code in (401, 403):
            self._set_error_reason("invalid_api_key")
            return []
        if resp.status_code in (404, 405):
            # No balance endpoint on this deployment — fall back to the legacy
            # monthly-limit shape of /api/usage.
            logger.debug("Ollama balance endpoint unavailable — falling back to /api/usage")
            legacy_cards = await self._get_ollama_usage_legacy(client, headers)
            # Same as the balance path: a signed-in cookie identifies the account
            # whichever usage endpoint answered.
            await self._record_cookie_identity(client)
            return legacy_cards
        if resp.status_code != 200:
            return []
        try:
            body = resp.json()
        except Exception:
            self._set_error_reason("missing_data")
            return []
        if not isinstance(body, dict):
            self._set_error_reason("missing_data")
            return []
        cards = self._build_cards_from_api_balance(body)
        allowance_card = next((c for c in cards if c.get("variant") == "allowance"), None)
        if allowance_card is not None:
            await self._enrich_from_settings_page(client, allowance_card)
        # After the data requests, and for every successful balance (a prepaid-only
        # account has no allowance card but is signed in with the same cookie).
        await self._record_cookie_identity(client)
        return cards

    async def _enrich_from_settings_page(
        self, client: httpx.AsyncClient, card: dict[str, Any]
    ) -> None:
        """Add the free-model list and plan badge from ``/settings`` (cookie only).

        Best effort: any failure leaves ``card`` untouched.
        """
        # _get_cookie_header sets current_input_source to the cookie's origin;
        # the card describes the API key's, so restore it afterwards.
        api_source = getattr(self, "current_input_source", "unknown")
        try:
            cookie_header = await self._get_cookie_header()
        except Exception as exc:
            logger.debug("Ollama settings cookie lookup failed: %s", scrub_log(str(exc)))
            cookie_header = None
        finally:
            self.current_input_source = api_source
        if not cookie_header or not self._validate_cookie_header(cookie_header):
            return
        try:
            resp = await http_request_with_retry(
                client,
                "GET",
                self.target_url,
                headers={**self.STATIC_HEADERS, "Cookie": cookie_header},
                timeout=self.TIMEOUT_SECONDS,
                follow_redirects=True,
            )
            if resp.status_code != 200:
                logger.debug("Ollama settings fetch returned %s", resp.status_code)
                return
            html = resp.text
            if self._looks_signed_out(html):
                logger.debug("Ollama settings page is signed out; skipping free-model list")
                return
            models = self._parse_free_models(html)
            plan = self._parse_plan_name(html)
        except Exception as exc:
            logger.debug("Ollama settings enrichment failed: %s", scrub_log(str(exc)))
            return
        if models:
            card["free_models"] = models
        if plan:
            card["tier"] = plan.lower()

    def _parse_profile_email(self, html: str) -> str | None:
        """The sign-in email from the profile page, or ``None`` when it is not there."""
        match = self.RE_PROFILE_EMAIL.search(html)
        if match:
            candidate = match.group(1)
        else:
            tag = self.RE_PROFILE_EMAIL_INPUT.search(html)
            value = self.RE_VALUE_ATTR.search(tag.group(0)) if tag else None
            candidate = value.group(1) if value else ""
        candidate = html_lib.unescape(candidate).strip()
        return candidate if re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", candidate) else None

    async def _record_cookie_identity(self, client: httpx.AsyncClient) -> None:
        """Resolve the cookie, if any, and record the account it is signed into.

        Used by the api path, whose card describes the API key: the cookie lookup
        sets ``current_input_source`` to the cookie's origin, so restore it.
        """
        api_source = getattr(self, "current_input_source", "unknown")
        try:
            cookie_header = await self._get_cookie_header()
        except Exception as exc:
            logger.debug("Ollama identity cookie lookup failed: %s", scrub_log(str(exc)))
            return
        finally:
            self.current_input_source = api_source
        if cookie_header and self._validate_cookie_header(cookie_header):
            await self._promote_cookie_identity(client, cookie_header)

    async def _promote_cookie_identity(self, client: httpx.AsyncClient, cookie_header: str) -> None:
        """Record which account the cookie is signed into as ``verified_identity``.

        The server compares it with the account the cookie's origin is tagged to and
        drops the tag when the browser switched users (#462). Best effort and bounded
        by ``IDENTITY_TIMEOUT_SECONDS``: a failed, slow, signed-out or unreadable
        profile page leaves the identity unset and never affects the card.
        """
        try:
            email = await asyncio.wait_for(
                self._fetch_profile_email(client, cookie_header),
                timeout=self.IDENTITY_TIMEOUT_SECONDS,
            )
        except Exception as exc:
            logger.debug(
                "Ollama profile identity lookup failed: %s",
                scrub_log(str(exc) or type(exc).__name__),
            )
            return
        if email:
            self.verified_identity = normalize_account_id(email)

    async def _fetch_profile_email(
        self, client: httpx.AsyncClient, cookie_header: str
    ) -> str | None:
        """The sign-in email from ``/settings/profile``, or ``None``.

        Whether the page is signed in is decided by the email element itself: a
        signed-out page has none, and ``_looks_signed_out`` would misfire on the
        profile page's own email form and any ``/login`` link.
        """
        resp = await http_request_with_retry(
            client,
            "GET",
            self.PROFILE_URL,
            headers={**self.STATIC_HEADERS, "Cookie": cookie_header},
            timeout=self.IDENTITY_TIMEOUT_SECONDS,
            follow_redirects=True,
        )
        if resp.status_code != 200:
            return None
        return self._parse_profile_email(resp.text)

    def _parse_free_models(self, html: str) -> list[str]:
        """Model names from the ``#free-plan-models`` element of the settings page."""
        match = self.RE_FREE_MODELS_BLOCK.search(html)
        if not match:
            return []
        names = [n.strip() for n in self.RE_LIBRARY_LINK.findall(match.group(1))]
        return list(dict.fromkeys(n for n in names if n))

    def _parse_plan_name(self, html: str) -> str | None:
        heading_idx = html.find("Cloud Usage")
        if heading_idx == -1:
            heading_idx = html.find("Included usage")
        if heading_idx == -1:
            return None
        window = html[heading_idx : heading_idx + self.WINDOW_PLAN]
        m = self.RE_PLAN_NAME.search(window) or self.RE_PLAN_NAME_FALLBACK.search(window)
        return m.group(1).strip() if m else None

    async def _get_ollama_usage_legacy(
        self, client: httpx.AsyncClient, headers: dict[str, str]
    ) -> list[dict[str, Any]]:
        """Fallback for deployments without `/api/balance`: the legacy
        monthly-limit shape of `/api/usage`.

        The spend report in the same payload is ignored on purpose — usage
        comes from the CLI sidecar, so a spend card would only duplicate it.
        """
        try:
            resp = await http_request_with_retry(
                client,
                "GET",
                self.USAGE_URL,
                headers=headers,
                timeout=self.TIMEOUT_SECONDS,
                follow_redirects=True,
            )
        except httpx.TimeoutException as exc:
            logger.warning("Ollama usage fetch timed out: %s", scrub_log(str(exc)))
            return []
        except Exception as exc:
            logger.warning("Ollama usage fetch failed: %s", scrub_log(str(exc)))
            return []
        if resp.status_code in (401, 403):
            self._set_error_reason("invalid_api_key")
            return []
        if resp.status_code != 200:
            return []
        try:
            body = resp.json()
        except Exception:
            self._set_error_reason("missing_data")
            return []
        if not isinstance(body, dict):
            self._set_error_reason("missing_data")
            return []
        return self._build_cards_from_api_usage(body)

    def _build_cards_from_api_balance(self, body: dict[str, Any]) -> list[dict[str, Any]]:
        """Build the quota card(s) from `/api/balance`.

        Two documented shapes:
        1. Included credits (current plans): ``balance_usd`` (what is left),
           ``allowance_usd`` (what the period is worth) and the ``period`` the
           allowance refills on. The web dashboard renders exactly this as
           "Free usage 0% used · refills in 3 weeks".
        2. Legacy plan limits: ``session`` / ``weekly`` entries carrying
           ``remaining_percent`` and ``resets_at``.

        Anything else is malformed quota data rather than a silent no-quota
        account.
        """
        self._no_monthly_cap = False
        included = body.get("included")
        purchased = self._purchased_balance(body)
        if included is None:
            if purchased is None:
                # Not a balance payload at all — an error page, or a schema
                # we do not know. Only an explicit purchased block proves
                # there is no included allowance; anything else is malformed
                # data, and reporting it as "no quota" would let the snapshot
                # reconciliation retire a working card.
                self._set_error_reason("missing_data")
                return []
            # A pay-as-you-go account. Report the purchased credits even at
            # $0 — an exhausted account is exactly when the card matters.
            return [self._make_credits_card(purchased)]
        if not isinstance(included, dict):
            self._set_error_reason("missing_data")
            return []

        cards = self._cards_from_included_credits(included, purchased)
        if cards is not None:
            return cards
        cards = self._cards_from_legacy_limits(included)
        if cards is not None:
            return cards
        self._set_error_reason("missing_data")
        return []

    def _cards_from_included_credits(
        self, included: dict[str, Any], purchased: float | None
    ) -> list[dict[str, Any]] | None:
        """Build the monthly allowance card from the included credits.

        Returns ``None`` when the payload is not the credits shape (so the
        caller can try the legacy limits shape), and a list otherwise — empty
        when the account has no allowance to meter.
        """
        if "balance_usd" not in included and "allowance_usd" not in included:
            return None
        balance = _to_float(included.get("balance_usd"))
        allowance = _to_float(included.get("allowance_usd"))
        if balance is None or allowance is None or balance < 0:
            self._set_error_reason("missing_data")
            return []
        if allowance <= 0:
            # Nothing to meter. Purchased credits are the balance then.
            if purchased is not None:
                return [self._make_credits_card(purchased)]
            self._no_monthly_cap = True
            return []
        balance = min(balance, allowance)

        period = included.get("period")
        reset_at = None
        period_from = None
        if isinstance(period, dict):
            reset_at = self._parse_timestamp(period.get("until"))
            period_from = self._parse_timestamp(period.get("from"))

        spent = allowance - balance
        pct = max(min(spent / allowance * 100.0, 100.0), 0.0)

        detail = f"${spent:.2f} of ${allowance:.2f} used"
        if purchased:
            detail += f" · +${purchased:.2f} usage credits"
        if reset_at:
            detail += f" · refills {reset_at.strftime('%b %d')}"

        now = datetime.now(UTC)
        return [
            {
                "service_name": "Ollama Cloud",
                "icon": "🦙",
                "remaining": f"{100 - pct:.1f}%",
                "unit": "remaining",
                "reset": human_delta(reset_at),
                "health": HealthCalculator.from_percentage(pct),
                "pace": PaceCalculator.estimate_longevity(pct, reset_at),
                "detail": detail,
                # Raw dollars: what the period cost against what it was worth.
                "used_value": spent,
                "limit_value": allowance,
                "pct_used": pct,
                "is_unlimited": False,
                "unit_type": "currency",
                "currency": "USD",
                "reset_at": reset_at.isoformat() if reset_at else None,
                # Transport extra: the allowance period start, so the server can
                # sum tracked event cost over the same window (untracked spend).
                "period_from": period_from.isoformat() if period_from else None,
                "account_label": self.account_label or "",
                "window_type": "monthly",
                # A distinct pool: the card's unit changed from percent (the
                # legacy monthly-limit shape) to currency, and merge_card_json
                # freezes the quota fields of a stored card whose unit differs.
                # A new pool lets the stale one be reconciled away instead.
                "variant": "allowance",
                "provider_id": "ollama",
                "tier": _tier_from_allowance(allowance),
                "data_source": self.DATA_SOURCE_API,
                "input_source": getattr(self, "current_input_source", "unknown"),
                "usage_url": "https://ollama.com/settings/billing",
                "updated_at": now.isoformat(),
            }
        ]

    def _cards_from_legacy_limits(self, included: dict[str, Any]) -> list[dict[str, Any]] | None:
        """Build cards for the legacy plan limits (`session` / `weekly`).

        Those plans meter a percentage per window instead of a dollar
        allowance; ``remaining_percent`` is what is left of the limit.
        Returns ``None`` when the payload carries neither window.
        """
        windows = (("session", "session"), ("weekly", "weekly"))
        if not any(isinstance(included.get(key), dict) for key, _ in windows):
            return None

        now = datetime.now(UTC)
        cards: list[dict[str, Any]] = []
        for key, window_type in windows:
            limit = included.get(key)
            if not isinstance(limit, dict):
                continue
            remaining_pct = _to_float(limit.get("remaining_percent"))
            if remaining_pct is None or not 0 <= remaining_pct <= 100:
                # One unreadable window must not cost the account its other
                # meters — skip it and keep the siblings.
                logger.warning("Ollama: skipping unreadable %s limit window", key)
                continue
            resets_at = self._parse_timestamp(limit.get("resets_at"))
            pct = 100.0 - remaining_pct
            cards.append(
                {
                    "service_name": "Ollama Cloud",
                    "icon": "🦙",
                    "remaining": f"{remaining_pct:.1f}%",
                    "unit": "remaining",
                    "reset": human_delta(resets_at),
                    "health": HealthCalculator.from_percentage(pct),
                    "pace": PaceCalculator.estimate_longevity(pct, resets_at),
                    "detail": f"{remaining_pct:.1f}% remaining · Ollama Cloud",
                    "used_value": pct,
                    "limit_value": 100.0,
                    "pct_used": pct,
                    "is_unlimited": False,
                    "unit_type": "percent",
                    "reset_at": resets_at.isoformat() if resets_at else None,
                    "account_label": self.account_label or "",
                    "window_type": window_type,
                    "provider_id": "ollama",
                    "tier": "cloud",
                    "data_source": self.DATA_SOURCE_API,
                    "input_source": getattr(self, "current_input_source", "unknown"),
                    "usage_url": "https://ollama.com/settings/billing",
                    "updated_at": now.isoformat(),
                }
            )
        if not cards:
            # Every window we could read was unreadable.
            self._set_error_reason("missing_data")
            return []
        return cards

    # Dashboard elements, by id. The inner text is read up to the closing tag, nested
    # markup stripped afterwards.
    RE_DASHBOARD_BALANCE = re.compile(
        r"id=[\"']extra-usage-balance[\"'][^>]*>(.*?)</", re.IGNORECASE | re.DOTALL
    )
    RE_DASHBOARD_USAGE = re.compile(
        r"id=[\"']dashboard-usage[\"'][^>]*>(.*?)</", re.IGNORECASE | re.DOTALL
    )
    RE_DASHBOARD_MONEY = re.compile(r"(<)?\s*\$\s*(\d[\d,]*(?:\.\d+)?)")

    @classmethod
    def _dashboard_text(cls, pattern: re.Pattern[str], html: str) -> str | None:
        match = pattern.search(html)
        if not match:
            return None
        text = html_lib.unescape(re.sub(r"<[^>]+>", "", match.group(1)))
        return " ".join(text.split()) or None

    @classmethod
    def _dashboard_money(cls, text: str | None) -> tuple[float, bool] | None:
        """``(amount, under_one_cent)`` from "$12.50" or "<$0.01"; ``None`` if unreadable."""
        if text is None:
            return None
        match = cls.RE_DASHBOARD_MONEY.fullmatch(text.strip())
        if not match:
            return None
        try:
            return float(match.group(2).replace(",", "")), bool(match.group(1))
        except ValueError:
            return None

    def _parse_dashboard(self, html: str) -> list[dict[str, Any]]:
        """The ``credits`` card from the dashboard's balance and month usage.

        Only the known element ids are read. An unreadable balance yields no card (a
        guess at an unseen layout could retire a working one); an unreadable month
        usage just leaves it out of the detail.
        """
        if self._looks_signed_out(html):
            self._set_error_reason("not_logged_in")
            return []
        balance = self._dashboard_money(self._dashboard_text(self.RE_DASHBOARD_BALANCE, html))
        if balance is None:
            logger.debug("Ollama: dashboard shows no readable credits balance")
            return []
        card = self._make_credits_card(balance[0])
        card["data_source"] = self.DATA_SOURCE_WEB
        card["usage_url"] = self.DASHBOARD_URL
        used = self._dashboard_money(self._dashboard_text(self.RE_DASHBOARD_USAGE, html))
        if used is not None:
            amount, under = used
            text = "<$0.01" if under else f"${amount:.2f}"
            card["detail"] = f"{card['detail']} · Used this month {text}"
        return [card]

    async def _fetch_dashboard_cards(
        self, client: httpx.AsyncClient, headers: dict[str, str]
    ) -> list[dict[str, Any]]:
        """GET the dashboard with the cookie; ``[]`` on any failure."""
        try:
            resp = await http_request_with_retry(
                client,
                "GET",
                self.DASHBOARD_URL,
                headers=headers,
                timeout=self.TIMEOUT_SECONDS,
                follow_redirects=True,
            )
        except Exception as exc:
            logger.debug("Ollama dashboard fetch error: %s", scrub_log(str(exc)))
            return []
        if resp.status_code == 200:
            return self._parse_dashboard(resp.text)
        if resp.status_code in (401, 403):
            self._set_error_reason("not_logged_in")
        else:
            logger.debug("Ollama dashboard fetch failed with status %s", resp.status_code)
        return []

    def _make_credits_card(self, purchased: float) -> dict[str, Any]:
        """Card for a pay-as-you-go account: purchased credits, no allowance."""
        now = datetime.now(UTC)
        return {
            "service_name": "Ollama Cloud",
            "icon": "🦙",
            "remaining": f"${purchased:.2f}",
            "unit": "remaining",
            "reset": "—",
            "health": HealthCalculator.from_balance(purchased),
            "pace": "Prepaid balance",
            "detail": "Usage credits · Ollama Cloud",
            "used_value": None,
            "limit_value": None,
            "pct_used": None,
            "is_unlimited": False,
            "unit_type": "currency",
            "currency": "USD",
            "reset_at": None,
            "account_label": self.account_label or "",
            "window_type": "rolling",
            "variant": "credits",
            "provider_id": "ollama",
            "tier": "cloud",
            "data_source": self.DATA_SOURCE_API,
            "input_source": getattr(self, "current_input_source", "unknown"),
            "usage_url": "https://ollama.com/settings/billing",
            "updated_at": now.isoformat(),
        }

    def _purchased_balance(self, body: dict[str, Any]) -> float | None:
        """Purchased (prepaid) credit balance in USD, if the payload reports one."""
        purchased = body.get("purchased")
        if not isinstance(purchased, dict):
            return None
        return _to_float(purchased.get("balance_usd"))

    def _parse_timestamp(self, value: Any) -> datetime | None:
        """Parse an upstream timestamp, tolerating missing or malformed values."""
        if not isinstance(value, str) or not value:
            return None
        try:
            return parse_iso8601_utc(value)
        except ValueError:
            logger.debug("Failed to parse Ollama reset date %r", value, exc_info=True)
            return None

    def _build_cards_from_api_usage(self, body: dict[str, Any]) -> list[dict[str, Any]]:
        """Legacy monthly limit shape of `/api/usage` (`limits.monthly.usage`).

        Only used when `/api/balance` is unavailable. The spend report in the
        same payload is deliberately ignored: usage comes from the CLI
        sidecar, so a spend card would only duplicate it.
        """
        self._no_monthly_cap = False
        now = datetime.now(UTC)
        now_iso = now.isoformat()

        limits = body.get("limits")
        if "limits" not in body:
            # Not the legacy shape: either a spend report (the account has
            # usage whose quota we cannot read here) or a payload we do not
            # understand. Both are malformed — only an explicit limits block
            # proves the account has no monthly cap, and treating anything
            # else as "no cap" would let the snapshot reconciliation retire a
            # working card.
            self._set_error_reason("missing_data")
            return []
        if limits is None:
            # An explicit null limit block: a plan without a monthly cap.
            self._no_monthly_cap = True
            return []
        if not isinstance(limits, dict):
            self._set_error_reason("missing_data")
            return []
        monthly = limits.get("monthly")
        if monthly is None:
            self._no_monthly_cap = True
            return []
        if not isinstance(monthly, dict):
            self._set_error_reason("missing_data")
            return []
        usage = _to_float(monthly.get("usage"))
        if usage is None or not 0 <= usage <= 1:
            self._set_error_reason("missing_data")
            return []
        pct = usage * 100.0
        card = {
            "service_name": "Ollama Cloud",
            "icon": "🦙",
            "remaining": f"{100 - pct:.1f}%",
            "unit": "remaining",
            "reset": "—",
            "health": HealthCalculator.from_percentage(pct),
            "pace": "—",
            "detail": f"{pct:.1f}% used · Ollama API",
            "used_value": pct,
            "limit_value": 100.0,
            "pct_used": pct,
            "is_unlimited": False,
            "unit_type": "percent",
            "reset_at": None,
            "account_label": self.account_label or "",
            "window_type": "monthly",
            "provider_id": "ollama",
            "tier": "cloud",
            "data_source": self.DATA_SOURCE_API,
            "input_source": getattr(self, "current_input_source", "unknown"),
            "usage_url": "https://ollama.com/settings/billing",
            "updated_at": now_iso,
        }
        return [card]

    async def _get_ollama_web(self, client: httpx.AsyncClient) -> list[dict[str, Any]]:
        """Cookie-scrape fallback — WorkOS /settings page parse."""
        cookie_header = await self._get_cookie_header()
        if not cookie_header:
            return []

        # Validate cookie header before making request (fail fast)
        if not self._validate_cookie_header(cookie_header):
            logger.debug("Cookie header missing recognized session cookie")
            return []

        # Merge static headers with dynamic Cookie
        headers = {**self.STATIC_HEADERS, "Cookie": cookie_header}
        self._api_key_configured = await self._has_api_key()

        cards: list[dict[str, Any]] = []
        try:
            # CRITICAL: set follow_redirects=True as Ollama often redirects to www. or /
            resp = await http_request_with_retry(
                client,
                "GET",
                self.target_url,
                headers=headers,
                timeout=self.TIMEOUT_SECONDS,
                follow_redirects=True,
            )
            if resp.status_code != 200:
                # The dashboard fallback has no session or weekly meters.
                self._request_failed = True
            if resp.status_code == 200:
                cards = self._parse_html(resp.text)
            elif resp.status_code in (401, 403):
                self._set_error_reason("not_logged_in")
                logger.debug("Ollama auth failed (401/403)")
            else:
                logger.debug(f"Ollama fetch failed with status {resp.status_code} at {resp.url}")
        except Exception as e:
            logger.debug(f"Ollama fetch error: {e}")
            self._request_failed = True

        if not cards:
            # The settings page no longer carries the quota: read it from the dashboard.
            cards = await self._fetch_dashboard_cards(client, headers)

        # Side information, after the data request and bounded, so it never gates the quota.
        # The profile address deliberately wins over a `header-email` the usage page
        # reported: the profile page is the one source that names the signed-in cookie.
        await self._promote_cookie_identity(client, cookie_header)
        return cards

    def _parse_html(self, html: str) -> list[dict[str, Any]]:
        """Parse the settings page HTML for usage data.

        Returns:
            Empty list if not logged in (signals to try fallback/error handler).
            Cards list if usage data found.
        """
        # Check if user is logged out
        if self._looks_signed_out(html):
            logger.debug("Ollama: user is not logged in")
            self._set_error_reason("not_logged_in")
            return []  # Empty list signals "not logged in" to error handler

        now = datetime.now(UTC)

        blocks = self._get_usage_blocks(html, now)
        if not blocks:
            if self.RE_USAGE_PAGE.search(html) and not self._api_key_configured:
                # A signed-in page that simply no longer carries the allowance:
                # not a parse failure of a known layout, and the cookie cannot
                # fix it; the API key reads the quota. With a key already
                # configured the advice would be wrong (the balance call failed
                # for another reason), so that case stays a parse failure,
                # whichever order the strategies ran in.
                logger.debug("Ollama: settings page shows no allowance meter")
                self._set_error_reason("usage_not_on_page")
                return []
            logger.debug("Ollama: no usage data found in response")
            self._set_error_reason("missing_data")
            return []

        # If we get here, we have data - parse normally

        # 1. Extract Plan Name
        # The badge sits next to the usage heading:
        #   <span>Included usage</span> <span class="... capitalize">free</span>
        # (legacy markup: "Cloud Usage"). Search a small window after the heading
        # to avoid matching usage blocks.
        plan_name = None
        heading_idx = html.find("Cloud Usage")
        if heading_idx == -1:
            heading_idx = html.find("Included usage")
        if heading_idx != -1:
            plan_window = html[heading_idx : heading_idx + self.WINDOW_PLAN]
            # Try specific pattern first (Swift approach), fallback to capitalize class
            plan_match = self.RE_PLAN_NAME.search(plan_window)
            if not plan_match:
                plan_match = self.RE_PLAN_NAME_FALLBACK.search(plan_window)
            if plan_match:
                plan_name = plan_match.group(1).strip()

        # 2. Extract Account Email
        email = None
        email_match = self.RE_EMAIL.search(html)
        if email_match:
            email = email_match.group(1).strip()

        # Identity Promotion: sync discovered email/name back to the token cache metadata
        if email and self.account_id:
            asyncio.create_task(
                token_cache.update_account_metadata(
                    "ollama", self.credential_account_id, name=email
                )
            )
            self.account_label = email
        if email and "@" in email:
            self.verified_identity = normalize_account_id(email)

        # 3. Build cards using already-parsed blocks (session/weekly first)
        order = {"session": 0, "weekly": 1}
        blocks.sort(key=lambda block: order.get(block["window_type"], 2))
        return [
            self._make_card("Ollama", block["window_type"], block, plan_name, email, now)
            for block in blocks
        ]

    def _get_usage_block(self, labels: list[str], html: str) -> dict[str, Any] | None:
        for label in labels:
            idx = html.find(label)
            if idx == -1:
                continue

            # Take a window of 800 chars after the label
            window = html[idx : idx + self.WINDOW_USAGE]

            # Parse percentage
            pct = None
            # Pattern 1a: "XX% used"
            pct_match = self.RE_PERCENT_USED.search(window)
            if pct_match:
                pct = float(pct_match.group(1))
            else:
                # Pattern 1b: "XX% remaining" → invert to get used %
                pct_match = self.RE_PERCENT_REMAINING.search(window)
                if pct_match:
                    pct = 100.0 - float(pct_match.group(1))
                else:
                    # Pattern 2: width fallback — Ollama bars show *remaining* width, so invert
                    pct_match = self.RE_WIDTH.search(window)
                    if pct_match:
                        pct = 100.0 - float(pct_match.group(1))

            if pct is None:
                continue

            # Parse reset date
            resets_at = None
            date_match = self.RE_DATA_TIME.search(window)
            if date_match:
                raw_date = date_match.group(1)
                try:
                    # ISO 8601 parsing
                    resets_at = parse_iso8601_utc(raw_date)
                except ValueError:
                    logger.debug("Failed to parse Ollama reset date %r", raw_date, exc_info=True)

            return {"used_percent": pct, "resets_at": resets_at}
        return None

    def _get_usage_blocks(self, html: str, now: datetime) -> list[dict[str, Any]]:
        """Parse every usage meter on the page.

        The WorkOS redesign replaced labeled usage blocks with `data-usage-track`
        meters whose aria-label carries the percentage; the label loop remains as
        the fallback for the pre-rename markup.
        """
        blocks = self._get_meter_blocks(html, now)
        if blocks:
            return blocks
        return self._get_label_blocks(html)

    def _parse_percent(self, text: str) -> float | None:
        pct_match = self.RE_PERCENT_USED.search(text)
        if pct_match:
            return float(pct_match.group(1))
        # "% remaining" and bar width both describe remaining capacity — invert
        pct_match = self.RE_PERCENT_REMAINING.search(text)
        if pct_match:
            return 100.0 - float(pct_match.group(1))
        pct_match = self.RE_WIDTH.search(text)
        if pct_match:
            return 100.0 - float(pct_match.group(1))
        return None

    def _parse_reset(self, text: str) -> datetime | None:
        date_match = self.RE_DATA_TIME.search(text)
        if not date_match:
            return None
        raw_date = date_match.group(1)
        try:
            return parse_iso8601_utc(raw_date)
        except ValueError:
            logger.debug("Failed to parse Ollama reset date %r", raw_date, exc_info=True)
            return None

    def _window_type_for(self, label: str, resets_at: datetime | None, now: datetime) -> str:
        lower_label = label.lower()
        for keyword, window_type in self.WINDOW_TYPE_KEYWORDS:
            if keyword in lower_label:
                return window_type
        # A concrete reset beats a vague plan-name keyword ("Free usage")
        if resets_at is not None:
            horizon = resets_at - now
            if horizon <= timedelta(days=1.5):
                return "daily"
            if horizon <= timedelta(days=8):
                return "weekly"
            if horizon <= timedelta(days=35):
                return "monthly"
            return "rolling"
        for keyword, window_type in self.WINDOW_TYPE_WEAK_KEYWORDS:
            if keyword in lower_label:
                return window_type
        return self.DEFAULT_WINDOW_TYPE

    def _get_meter_blocks(self, html: str, now: datetime) -> list[dict[str, Any]]:
        """Parse WorkOS `data-usage-track` meters (aria-label carries the %)."""
        blocks: list[dict[str, Any]] = []
        seen_types: set[str] = set()

        for tag_match in self.RE_USAGE_TRACK_TAG.finditer(html):
            label_match = self.RE_ARIA_LABEL.search(tag_match.group(0))
            if not label_match:
                continue
            label = label_match.group(1).strip()

            # aria-label is authoritative; the visible text is only a fallback
            window = html[tag_match.end() : tag_match.end() + self.WINDOW_USAGE]
            pct = self._parse_percent(label)
            if pct is None:
                pct = self._parse_percent(window)
            if pct is None:
                continue

            resets_at = self._parse_reset(window)
            window_type = self._window_type_for(label, resets_at, now)
            if window_type in seen_types:
                logger.debug(
                    "Ollama: skipping meter %r — window_type %r already collected",
                    label,
                    window_type,
                )
                continue
            seen_types.add(window_type)
            blocks.append({"used_percent": pct, "resets_at": resets_at, "window_type": window_type})

        return blocks

    def _get_label_blocks(self, html: str) -> list[dict[str, Any]]:
        """Parse legacy labeled blocks ("Session usage" / "Weekly usage" + bar)."""
        blocks: list[dict[str, Any]] = []
        label_types = (
            ("Session usage", "session"),
            ("Hourly usage", "session"),
            ("Weekly usage", "weekly"),
        )

        for label, window_type in label_types:
            if any(block["window_type"] == window_type for block in blocks):
                continue
            idx = html.find(label)
            if idx == -1:
                continue

            window = html[idx : idx + self.WINDOW_USAGE]
            pct = self._parse_percent(window)
            if pct is None:
                continue

            blocks.append(
                {
                    "used_percent": pct,
                    "resets_at": self._parse_reset(window),
                    "window_type": window_type,
                }
            )

        return blocks

    def _make_card(
        self,
        service_name: str,
        window_type: str,
        block: dict[str, Any],
        plan: str | None,
        email: str | None,
        now: datetime,
    ) -> dict[str, Any]:
        pct = block["used_percent"]
        resets_at = block["resets_at"]

        detail = f"{pct:.1f}% used"
        if plan:
            detail = f"{plan} · {detail}"
        if email:
            detail = f"{detail} · {email}"

        return {
            "service_name": service_name,
            "window_type": window_type,
            "icon": "🦙",
            "remaining": f"{(100 - pct):.1f}%",
            "unit": "remaining",
            "reset": human_delta(resets_at),
            "health": HealthCalculator.from_percentage(pct),
            "pace": PaceCalculator.estimate_longevity(pct, resets_at),
            "detail": detail,
            "used_value": pct,
            "limit_value": 100.0,
            "unit_type": "percent",
            "reset_at": resets_at.isoformat() if resets_at else None,
            "account_label": email,
            "data_source": self.DATA_SOURCE_WEB,
            "input_source": getattr(self, "current_input_source", "unknown"),
            "tier": plan.lower() if plan else "free",
            "usage_url": self.target_url,
            "updated_at": now.isoformat(),
        }

    async def _error_handler(self) -> list[dict[str, Any]]:
        error_type = self.ERROR_TYPE_MAP.get(self._last_error_reason, "unknown")
        message = self.ERROR_MESSAGES.get(
            self._last_error_reason, "Not logged in or parsing failed"
        )

        return [error_card("Ollama Cloud", "🦙", message, error_type=error_type)]
