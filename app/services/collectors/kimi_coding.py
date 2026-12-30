"""
Kimi Coding (Kimi For Coding) quota collector.

Collection Strategies (both standalone-capable, UI-reorderable):
- api:  GET {base}/coding/v1/usages — Kimi Code API key
        (DB > env > token-cache api_key slot > CLI credential)
- web:  POST www.kimi.com/apiv2/.../GetUsages + GetSubscriptionStats +
        GetSubscription — kimi-auth cookie

Strategy merge semantics (see collect()): strategies run in their resolved
(user-reorderable) order; the FIRST successful strategy provides the base
cards and every later success enriches it — adding windows the base lacks
(the Code API omits the weekly window on legacy plans), filling the tier
badge and account identity (the api strategy's /me call provides both on its
own), and upgrading ratio-only cards to real counts when available.
Inactive windows are suppressed, not merged in (see below).

Live response notes (verified 2026-09-18 against a Pro plan):
- Code API returns `limits[]` (5h counts), ratio pools under `usages`
  (`limit_5h`, `limit_7d`, `limit_month_total`, `limit_month_code`) and
  `booster_wallet`. `limit_5h.used_ratio` demonstrably lags the counts
  (0% vs a real 47%) — counts always win for the 5h window.
- `GET {base}/coding/v1/me` (enrichment, non-fatal) returns the account
  identity: `email` (-> account_label, so quota cards canonicalize onto the
  email account with no manual label), `user_level_name` (tier badge without
  the web cookie), and `goods_version` (2 = V2: weekly window suppressed).
  The `sub`/`user_id` claim of every kimi JWT (CLI token, web cookie) equals
  this `user_id` — one stable identity across all credential types.
- Pro plan (GOODS_VERSION_V2): 5h session limit 100, monthly credit pool.
  NO `usage` (weekly counts), `user`, or `version` fields — tier only comes
  from the web GetSubscription goods.title. The web calls still report a
  vestigial weekly window (ratelimitCode7d / GetUsages weekly detail) and a
  `limit_month_code` pool that never accrues (coding draws from the total
  pool); both are suppressed so Pro shows session + monthly total only:
  - weekly: hidden when GetSubscription goods.version == GOODS_VERSION_V2
    (V2 plans are session + monthly; the weekly window is a legacy V1-tier
    quota). The Code API omits it entirely on V2.
  - monthly "code" variant: hidden when the total pool has accrued usage
    (>0) but the code pool sits at exactly 0 — proof the code pool isn't
    the binding one. Both at 0 (fresh month) is ambiguous, so the card
    stays until usage disambiguates.
- CLI credential (~/.kimi-code/credentials/kimi-code*.json — kimi-cli writes
  a per-install kimi-code-env-<hash>.json) is read-only; the refresh token is
  never used. A token is fresh when expires_at > now + 60s (CodexBar parity).

See Also:
- kimi_api.py for Moonshot Open Platform balance (different service)
- docs/collectors/kimi_coding.md

Error Handling:
- No auth: Returns error card
- API errors: Returns error card (401 with explicit API key = invalid key)
"""

import asyncio
import logging
import uuid
from datetime import UTC, datetime
from typing import Any

import httpx

logger = logging.getLogger(__name__)

from app.core.config import settings
from app.core.date_utils import parse_iso8601_utc
from app.core.kimi_device import normalize_device_id
from app.core.utils import IdentityExtractor, error_card, http_request_with_retry, human_delta
from app.services.collectors.base import BaseCollector
from app.services.credentials.provider import credential_provider
from app.services.token_cache import token_cache

# Namespace for the deterministic X-Msh-Device-Id (see _kimi_code_identity_headers).
_DEVICE_ID_NAMESPACE = uuid.UUID("6f1c1e0a-5b8e-4f4e-9a57-3d1f0c2b7a11")

# GOODS_VERSION_V1 membership-level -> display name (CodexBar parity). V2 goods
# carry real titles and are taken verbatim from GetSubscription instead.
_MEMBERSHIP_LEVEL_NAMES_V1 = {
    "LEVEL_FREE": "Adagio",
    "LEVEL_TRIAL": "Andante",
    "LEVEL_BASIC": "Moderato",
    "LEVEL_INTERMEDIATE": "Allegretto",
    "LEVEL_ADVANCED": "Allegro",
}

_WEB_BASE = "https://www.kimi.com/apiv2"
_USAGE_URL = f"{_WEB_BASE}/kimi.gateway.billing.v1.BillingService/GetUsages"
_SUBSCRIPTION_STATS_URL = (
    f"{_WEB_BASE}/kimi.gateway.membership.v2.MembershipService/GetSubscriptionStats"
)
_SUBSCRIPTION_URL = f"{_WEB_BASE}/kimi.gateway.membership.v2.MembershipService/GetSubscription"


class KimiCodingCollector(BaseCollector):
    """Collector for Kimi Coding quotas (5h session / weekly / monthly)."""

    PROVIDER_ID = "kimi_coding"
    COMPLETE_SNAPSHOT = True
    DEFAULT_WINDOW_TYPE = "weekly"

    STRATEGIES: dict[str, tuple[str, str] | tuple[str, str, dict]] = {
        "api": ("Code API (key/CLI)", "_strategy_code_api"),
        "web": ("Web (cookie)", "_strategy_web"),
    }

    USAGE_URL = "https://www.kimi.com/code/console"

    _WEB_HEADERS = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "User-Agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/133.0.0.0 Safari/537.36"
        ),
        "Referer": "https://www.kimi.com/code/console",
        "Origin": "https://www.kimi.com",
        "connect-protocol-version": "1",
        "x-msh-platform": "web",
    }

    def __init__(self, account_id: str | None = None, account_label: str | None = None):
        super().__init__(account_id=account_id, account_label=account_label)
        # Set when a CLI credential file exists but its access token is past
        # expires_at — surfaces a re-login hint instead of a silent no-card.
        self._stale_cli_token = False

    async def is_configured(self) -> bool:
        """True when any credential source is present (API key, CLI token, cookie).

        A stale (expired) CLI token counts as configured so SmartCollector does
        not silently skip the card — collection runs and _error_handler emits a
        re-login hint instead of the card disappearing.
        """
        return (
            await self._resolve_code_bearer() is not None
            or self._stale_cli_token
            or await self._resolve_cookie() is not None
        )

    # ------------------------------------------------------------------
    # Strategy orchestration: first success = base, later = enrichment.
    # ------------------------------------------------------------------

    async def collect(self, client: httpx.AsyncClient) -> list[dict[str, Any]]:
        strategies = self.resolve_strategies()
        if not strategies:
            return await super().collect(client)

        self._request_failed = False
        cards: dict[tuple[str | None, str | None], dict[str, Any]] = {}
        tier: str | None = None
        best_error: dict[str, Any] | None = None

        for method, s_id in strategies:
            try:
                results = await method(client)
            except Exception as e:
                logger.warning("Kimi Coding strategy %s failed: %s", s_id, e)
                self._request_failed = True
                await asyncio.to_thread(self._record_strategy_error, e)
                continue

            if self._is_error_result(results):
                # An empty result is a strategy with no credential (request
                # failures flag themselves); an error card is a failed one.
                if results:
                    self._request_failed = True
                    err_card = results[0]
                    prio = self.ERROR_PRIORITY.get(err_card.get("error_type", "unknown"), 0)
                    best_prio = (
                        self.ERROR_PRIORITY.get(best_error.get("error_type", "unknown"), -1)
                        if best_error
                        else -1
                    )
                    if prio > best_prio:
                        best_error = err_card
                continue

            for card in results:
                if card.get("tier") and tier is None:
                    tier = card["tier"]
                key = (card.get("window_type"), card.get("variant"))
                existing = cards.get(key)
                if existing is None:
                    cards[key] = card
                elif existing.get("used_value") is None and card.get("used_value") is not None:
                    # Real request counts beat ratio-only percentages.
                    cards[key] = card

        results = list(cards.values())
        if tier:
            for card in results:
                card.setdefault("tier", tier)

        if not results:
            results = [best_error] if best_error else await self._error_handler()
        return self._tag_results(results)

    # ------------------------------------------------------------------
    # Legacy abstract hooks (unused — STRATEGIES path drives collect()).
    # ------------------------------------------------------------------

    async def _primary_strategy(self, client: httpx.AsyncClient) -> list[dict[str, Any]]:
        return []

    def _fallback_strategies(self) -> list[Any]:
        return []

    async def _error_handler(self) -> list[dict[str, Any]]:
        """Return fallback error when nothing could collect."""
        if not await self._resolve_code_bearer() and not await self._resolve_cookie():
            if self._stale_cli_token:
                return [
                    error_card(
                        "Kimi Coding",
                        "🌙",
                        "Kimi Code CLI token expired — re-login with the CLI or set KIMI_CODE_API_KEY",
                        error_type="auth_failed",
                    )
                ]
            return [
                error_card(
                    "Kimi Coding",
                    "🌙",
                    "No Auth (set KIMI_CODE_API_KEY, sign in with Kimi Code CLI, or paste kimi-auth cookie)",
                    error_type="missing_config",
                )
            ]
        return [error_card("Kimi Coding", "🌙", "API Collection Failed", error_type="api_error")]

    # ------------------------------------------------------------------
    # Credential resolution
    # ------------------------------------------------------------------

    async def _resolve_code_bearer(self) -> tuple[str, str, bool, str | None] | None:
        """
        Resolve a Bearer token for the Code API, plus its input source.

        Priority: DB API key (config) > KIMI_CODE_API_KEY env > token-cache
        ``api_key`` slot (dashboard-paste mirror / opencode CLI discovery) >
        Kimi Code CLI access token (sidecar-pushed), which must
        be fresh (expires_at > now + 60s). Returns (token, input_source, is_cli, device_id).
        """
        account_id = getattr(self, "credential_account_id", None) or self.account_id or "default"
        selected = token_cache.current_source_tokens("kimi_coding", account_id)
        if selected and selected.get("cli_access_token") and not selected.get("api_key"):
            # The generic API-key accessor aliases OAuth bearers. Keep a pinned
            # CLI bundle on its own path so its expiry and device headers apply.
            cli = await self._resolve_cli_token()
            return (cli[0], cli[1], True, cli[2]) if cli else None

        key = await asyncio.to_thread(
            credential_provider.get_provider_api_key, "kimi_coding", account_id=account_id
        )
        if self._is_valid_credential(key):
            return key, self.INPUT_SOURCE_CONFIG, False, None  # type: ignore[return-value]

        if account_id == "default" and self._is_valid_credential(settings.KIMI_CODE_API_KEY):
            return settings.KIMI_CODE_API_KEY, self.INPUT_SOURCE_SERVER, False, None

        # Dashboard paste (mirrored by the provider PUT and by
        # _sync_manual_config_to_cache) and the opencode CLI's
        # kimi-code-plan-global key both land in the token cache under
        # ``api_key``. An account-keyed row never reaches the legacy
        # unscoped DB read above, so this is its only path (issue #343).
        # ``or "default"`` mirrors the cookie/CLI readers: config creds live
        # under "default" regardless of the collector's resolved identity,
        # and passing None would fall back to the newest cached account.
        cache_data = await token_cache.get_with_metadata("kimi_coding", account_id=account_id)
        if cache_data:
            tokens, metadata = cache_data
            cached_key = tokens.get("api_key")
            if self._is_valid_credential(cached_key):
                source = metadata.get("source") or "sidecar"
                input_source = (
                    self.INPUT_SOURCE_CONFIG
                    if source in ("config", "manual_config")
                    else self.INPUT_SOURCE_SIDECAR
                )
                return cached_key, input_source, False, None

        cli = await self._resolve_cli_token()
        if cli:
            return cli[0], cli[1], True, cli[2]
        return None

    async def _resolve_cli_token(self) -> tuple[str, str, str | None] | None:
        """
        Read-only access token from the Kimi Code CLI credential file.

        Source: ~/.kimi-code/credentials/kimi-code*.json (globbed — kimi-cli writes
        a per-install kimi-code-env-<hash>.json), as parsed by the sidecar and
        pushed into the token cache, or via the registry file rule in
        credential_provider. This collector itself never reads the CLI's files
        or its device_id. The refresh token is never used (CodexBar parity — the official
        CLI owns the refresh flow; when the token lapses, re-login).
        """
        candidates: list[tuple[str, Any, str, str | None]] = []
        self._stale_cli_token = False

        # Local file (registry rule) — access_token + expires_at together.
        try:
            creds = await asyncio.to_thread(credential_provider.get_credentials, "kimi_coding")
            if creds.get("cli_access_token"):
                candidates.append(
                    (
                        creds["cli_access_token"],
                        creds.get("cli_expires_at"),
                        creds.sources.get("cli_access_token", "server"),
                        normalize_device_id(creds.get("cli_device_id")),
                    )  # type: ignore[arg-type]
                )
        except Exception:
            logger.debug("Kimi Code CLI credential file unreadable", exc_info=True)

        # Sidecar-pushed token cache.
        try:
            cache_data = await token_cache.get_with_metadata(
                "kimi_coding",
                account_id=(
                    getattr(self, "credential_account_id", None) or self.account_id or "default"
                ),
            )
            if cache_data:
                value, meta = cache_data
                token = (value or {}).get("cli_access_token")
                if token:
                    candidates.append(
                        (
                            token,
                            (value or {}).get("cli_expires_at"),
                            "sidecar",
                            normalize_device_id((value or {}).get("cli_device_id")),
                        )
                    )
        except Exception:
            logger.debug("Kimi Code CLI token cache unreadable", exc_info=True)

        for token, expires_at, source, device_id in candidates:
            if self._is_cli_token_fresh(expires_at):
                return token, source, device_id
        if candidates:
            self._stale_cli_token = True
        return None

    @staticmethod
    def _is_cli_token_fresh(expires_at: Any) -> bool:
        """expires_at (epoch seconds, int/float/str) must be > now + 60s."""
        try:
            exp = float(expires_at)
        except (TypeError, ValueError):
            return False
        return exp > datetime.now(UTC).timestamp() + 60

    async def _resolve_cookie(self) -> tuple[str, str] | None:
        """
        Resolve the kimi-auth web cookie.

        Priority: DB-stored session cookie (manual override) > KIMI_AUTH_TOKEN env
        > sidecar-pushed browser cookie.
        """
        account_id = getattr(self, "credential_account_id", None) or self.account_id or "default"
        db_token = await asyncio.to_thread(
            credential_provider.get_provider_session_cookie, "kimi_coding", account_id=account_id
        )
        if self._is_valid_credential(db_token):
            return db_token, self.INPUT_SOURCE_CONFIG  # type: ignore[return-value]

        if account_id == "default" and self._is_valid_credential(settings.KIMI_AUTH_TOKEN):
            return settings.KIMI_AUTH_TOKEN, self.INPUT_SOURCE_SERVER

        cache_data = await token_cache.get_with_metadata("kimi_coding", account_id=account_id)
        if cache_data:
            value, _meta = cache_data
            token = (value or {}).get("cookie_kimi-auth") or (value or {}).get("session_cookie")
            if self._is_valid_credential(token):
                return token, self.INPUT_SOURCE_SIDECAR
        return None

    def _kimi_code_identity_headers(self, device_id: str | None = None) -> dict[str, str]:
        """Prefer the selected CLI bundle's device ID; otherwise derive the stable fallback."""
        account_id = getattr(self, "credential_account_id", None) or self.account_id or "default"
        return {
            "X-Msh-Platform": "kimi_code_cli",
            "X-Msh-Device-Id": normalize_device_id(device_id)
            or uuid.uuid5(_DEVICE_ID_NAMESPACE, f"kimi_coding:{account_id}").hex,
        }

    # ------------------------------------------------------------------
    # api strategy — GET {base}/coding/v1/usages
    # ------------------------------------------------------------------

    async def _strategy_code_api(self, client: httpx.AsyncClient) -> list[dict[str, Any]]:
        """Collect via the Kimi Code API (API key or CLI access token)."""
        resolved = await self._resolve_code_bearer()
        if resolved is None:
            return []
        token, input_source, is_cli, device_id = resolved

        base = (settings.KIMI_CODE_BASE_URL or "https://api.kimi.com").rstrip("/")
        endpoint = f"{base}/coding/v1/usages"
        headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
        if is_cli:
            headers.update(self._kimi_code_identity_headers(device_id))

        try:
            resp = await http_request_with_retry(
                client, "GET", endpoint, headers=headers, timeout=10.0
            )
        except (httpx.RequestError, ValueError):
            self._request_failed = True
            return []

        if resp.status_code == 401 and not is_cli:
            return [
                error_card(
                    "Kimi Coding",
                    "🌙",
                    "Invalid API Key (401) — check the key from kimi.com/code/console",
                    error_type="auth_failed",
                )
            ]
        if resp.status_code != 200:
            self._request_failed = True
            return []

        try:
            data = resp.json()
        except ValueError:
            self._request_failed = True
            return []
        cards = self._parse_code_api_response(data, input_source)
        me = await self._fetch_code_api_me(client, base, headers)
        if me:
            self._apply_me_enrichment(cards, me)
        return cards

    async def _fetch_code_api_me(
        self, client: httpx.AsyncClient, base: str, headers: dict[str, str]
    ) -> dict[str, Any] | None:
        """GET {base}/coding/v1/me — account identity (email), tier, goods version.

        Enrichment only: any failure (network, 401/404, bad JSON) returns None
        and the quota cards stand on their own. Works with the API key; the
        CLI access token uses the same Bearer pattern (unverified live).
        """
        try:
            resp = await http_request_with_retry(
                client, "GET", f"{base}/coding/v1/me", headers=headers, timeout=5.0
            )
            if resp.status_code != 200:
                return None
            data = resp.json()
            return data if isinstance(data, dict) else None
        except (httpx.RequestError, ValueError):
            logger.debug("Kimi Code API /me enrichment failed", exc_info=True)
            return None

    def _apply_me_enrichment(self, cards: list[dict[str, Any]], me: dict[str, Any]) -> None:
        """Apply /me identity data to the parsed cards.

        - email -> self.account_label: _tag_results propagates it to every card
          and resolve_account_id canonicalizes the card onto the email account —
          no manual account label needed for the quota cards to merge with
          pass-through OpenCode events.
        - user_level_name -> tier, only on cards without one (the legacy V1
          membership mapping wins when both exist).
        - goods_version == 2 -> drop weekly cards: V2 plans have no real weekly
          quota (belt-and-braces for legacy-shape responses that still carry a
          vestigial weekly window).
        """
        email = str(me.get("email") or "").strip()
        if email and "@" in email:
            # Adopt the email only when no explicit user label is set — same
            # guard as BaseCollector._tag_results — and keep the cache in sync.
            explicit = self.account_label_cache and self.account_label_cache.lower() != "default"
            if not explicit:
                self.account_label = email
                self.account_label_cache = email

        tier = str(me.get("user_level_name") or "").strip()
        if tier:
            for card in cards:
                card.setdefault("tier", tier)

        if me.get("goods_version") == 2:
            remaining = [c for c in cards if c.get("window_type") != "weekly"]
            # Keep the vestigial weekly card rather than reducing a successful
            # collect to zero cards (which would surface an error card).
            if remaining:
                cards[:] = remaining

    def _parse_code_api_response(
        self, data: dict[str, Any], input_source: str
    ) -> list[dict[str, Any]]:
        """
        Parse the Code API usage response into cards.

        Handles both shapes: legacy counts (`usage` weekly + `limits[]` 5h) and
        ratio pools (`usages.limit_5h/limit_7d/limit_month_total/limit_month_code`).
        Counts take precedence for the 5h window (the `limit_5h` ratio lags).
        """
        cards: list[dict[str, Any]] = []

        # Legacy weekly counts.
        weekly_detail = data.get("usage") or {}
        weekly_card = self._card_from_detail(
            weekly_detail, "weekly", input_source, label="Weekly quota"
        )
        if weekly_card:
            cards.append(weekly_card)

        # 5h window counts from `limits[]` (present in both old and new shapes).
        rate_limit = None
        for limit in data.get("limits") or []:
            window = limit.get("window") or {}
            if (window.get("duration"), window.get("timeUnit")) == (300, "TIME_UNIT_MINUTE"):
                rate_limit = limit.get("detail") or {}
                break
        if rate_limit is None and data.get("limits"):
            rate_limit = (data["limits"][0] or {}).get("detail") or {}
        session_card = self._card_from_detail(
            rate_limit, "session", input_source, icon="⏱️", label="5h rate limit"
        )
        if session_card:
            cards.append(session_card)

        # Ratio pools — monthly variants, weekly fallback, 5h only if no counts.
        pools = data.get("usages") or {}
        if isinstance(pools, dict):
            if weekly_card is None:
                weekly_card = self._card_from_ratio(
                    pools.get("limit_7d"), "weekly", input_source, label="Weekly quota"
                )
                if weekly_card:
                    cards.append(weekly_card)

            monthly_total = self._card_from_ratio(
                pools.get("limit_month_total"),
                "monthly",
                input_source,
                label="Monthly Total",
                variant="total",
            )
            if monthly_total:
                cards.append(monthly_total)

            monthly_code = self._monthly_code_card(
                pools.get("limit_month_code"), pools.get("limit_month_total"), input_source
            )
            if monthly_code:
                cards.append(monthly_code)

            if session_card is None:
                session_card = self._card_from_ratio(
                    pools.get("limit_5h"),
                    "session",
                    input_source,
                    icon="⏱️",
                    label="5h rate limit",
                )
                if session_card:
                    cards.append(session_card)

        for card in cards:
            card["data_source"] = self.DATA_SOURCE_API

        tier = self._tier_from_membership(data)
        if tier:
            for card in cards:
                card["tier"] = tier

        return cards

    def _tier_from_membership(self, data: dict[str, Any]) -> str | None:
        """membership level -> tier name. V1 goods map to canonical names; a V2
        or unknown version means the enum is meaningless — return the raw level."""
        user = data.get("user") or {}
        membership = user.get("membership") or {}
        level = str(membership.get("level") or "").strip()
        if not level or level == "LEVEL_UNSPECIFIED":
            return None
        version = data.get("version")
        if version not in (None, "GOODS_VERSION_V1"):
            return level
        return _MEMBERSHIP_LEVEL_NAMES_V1.get(level, level)

    # ------------------------------------------------------------------
    # web strategy — cookie: GetUsages + GetSubscriptionStats + GetSubscription
    # ------------------------------------------------------------------

    async def _strategy_web(self, client: httpx.AsyncClient) -> list[dict[str, Any]]:
        """Collect via the kimi web gateway (cookie auth). Standalone-capable."""
        resolved = await self._resolve_cookie()
        if resolved is None:
            return []
        token, input_source = resolved
        headers = {**self._WEB_HEADERS, "Authorization": f"Bearer {token}"}

        # Primary: GetUsages (5h counts + weekly counts).
        usage_data: dict[str, Any] = {}
        usage_answered = False
        try:
            resp = await http_request_with_retry(
                client,
                "POST",
                _USAGE_URL,
                headers=headers,
                json={"scope": ["FEATURE_CODING"]},
                timeout=10.0,
            )
            if resp.status_code in (401, 403):
                return [
                    error_card(
                        "Kimi Coding",
                        "🌙",
                        "Kimi auth token invalid or expired — re-login at kimi.com/code",
                        error_type="auth_failed",
                    )
                ]
            if resp.status_code == 200:
                usage_data = resp.json()
                usage_answered = True
                if input_source == self.INPUT_SOURCE_SIDECAR:
                    self._note_cookie_subject(token)
        except (httpx.RequestError, ValueError, KeyError, TypeError):
            # Non-fatal: the strategy may still build cards from the other
            # web calls, or degrade to an error card downstream.
            logger.debug("Kimi web GetUsages failed", exc_info=True)
        if not usage_answered:
            self._request_failed = True

        # Enrichment: subscription stats (accurate 5h/weekly ratios, monthly pool).
        stats_data: dict[str, Any] = {}
        stats_answered = False
        try:
            resp = await http_request_with_retry(
                client, "POST", _SUBSCRIPTION_STATS_URL, headers=headers, json={}, timeout=10.0
            )
            if resp.status_code == 200:
                stats_data = resp.json()
                stats_answered = True
        except (httpx.RequestError, ValueError, KeyError, TypeError):
            # Enrichment only — GetUsages counts still stand on their own.
            logger.debug("Kimi web GetSubscriptionStats failed", exc_info=True)
        if not stats_answered:
            # The monthly pool cards come from this call alone.
            self._request_failed = True

        # Enrichment: subscription (plan title -> tier, goods version -> which
        # windows are active). Never fatal.
        plan_title: str | None = None
        goods_version: str | None = None
        try:
            resp = await http_request_with_retry(
                client, "POST", _SUBSCRIPTION_URL, headers=headers, json={}, timeout=5.0
            )
            if resp.status_code == 200:
                plan_title, goods_version = self._plan_info_from_subscription(resp.json())
        except (httpx.RequestError, ValueError, KeyError, TypeError):
            # Enrichment only — cards render fine without the tier badge. The
            # weekly suppression is inactive on this fallback (goods_version is
            # unknown), so a V2 plan may briefly show the vestigial weekly card.
            logger.debug("Kimi web GetSubscription failed", exc_info=True)

        if not usage_answered and not stats_data:
            # An outage, not an empty plan: a healthy card here would retire the
            # account's real ones.
            return [
                error_card("Kimi Coding", "🌙", "API Collection Failed", error_type="api_error")
            ]

        cards = self._parse_web_response(usage_data, stats_data, input_source, goods_version)
        if plan_title:
            for card in cards:
                card["tier"] = plan_title
        return cards

    def _note_cookie_subject(self, token: str) -> None:
        """Remember whose login a *sidecar-reported* cookie is (its JWT ``sub``) once Kimi accepted it.

        The claim only feeds a comparison with the value recorded for this source, so a
        browser switching users is noticed; it is never used to name an account.
        """
        subject = IdentityExtractor.extract_jwt_payload(token).get("sub")
        if isinstance(subject, str) and subject.strip():
            self.verified_subject = subject.strip()

    @staticmethod
    def _plan_info_from_subscription(data: dict[str, Any]) -> tuple[str | None, str | None]:
        """(plan title, goods version) from GetSubscription; (None, None) when
        inactive. The goods version drives inactive-window suppression."""
        subscription = data.get("subscription") or {}
        if subscription.get("active") is not True:
            return None, None
        if subscription.get("status") != "SUBSCRIPTION_STATUS_ACTIVE":
            return None, None
        goods = subscription.get("goods") or {}
        title = str(goods.get("title") or "").strip() or None
        version = str(goods.get("version") or "").strip() or None
        return title, version

    def _parse_web_response(
        self,
        usage_data: dict[str, Any],
        stats_data: dict[str, Any],
        input_source: str,
        goods_version: str | None = None,
    ) -> list[dict[str, Any]]:
        """Merge GetUsages counts with GetSubscriptionStats ratios into cards.

        `goods_version` comes from GetSubscription and gates inactive-window
        suppression (V2 plans have no real weekly quota — see module docstring).
        """
        cards: list[dict[str, Any]] = []

        usages = usage_data.get("usages") or []
        coding = None
        for u in usages:
            if u.get("scope") == "FEATURE_CODING":
                coding = u
                break
        if coding is None and usages:
            coding = usages[0]

        if not usage_data.get("usages") and not stats_data:
            return [
                {
                    "service_name": "Kimi Coding",
                    "icon": "🌙",
                    "remaining": "No active plan",
                    "unit": "quota",
                    "reset": "—",
                    "health": "good",
                    "pace": "N/A",
                    "detail": "No active plan",
                    "data_source": self.DATA_SOURCE_WEB,
                    "input_source": input_source,
                    "is_unlimited": False,
                    "unit_type": "unknown",
                    "updated_at": datetime.now(UTC).isoformat(),
                }
            ]

        # 5h session: real counts from GetUsages (the stats ratio is a cross-check).
        rate_detail = None
        if coding:
            limits = coding.get("limits") or []
            if limits:
                rate_detail = (limits[0] or {}).get("detail") or {}
        session_card = self._card_from_detail(
            rate_detail, "session", input_source, icon="⏱️", label="5h rate limit"
        )
        if session_card:
            cards.append(session_card)

        # Weekly: prefer the dedicated ratelimitCode7d ratio (the GetUsages
        # weekly detail's `used` is often absent, showing a misleading 0%).
        # V2 goods have no real weekly window — the API still reports a
        # vestigial ratelimitCode7d, so suppress the card there.
        weekly_card = None
        rl7d = stats_data.get("ratelimitCode7d") or {}
        if (
            goods_version != "GOODS_VERSION_V2"
            and rl7d.get("enabled", True)
            and rl7d.get("ratio") is not None
        ):
            weekly_card = self._card_from_ratio(
                {"used_ratio": rl7d.get("ratio"), "reset_time": rl7d.get("resetTime")},
                "weekly",
                input_source,
                label="Weekly quota",
            )
        if weekly_card is None and coding and goods_version != "GOODS_VERSION_V2":
            weekly_card = self._card_from_detail(
                coding.get("detail") or {}, "weekly", input_source, label="Weekly quota"
            )
        if weekly_card:
            cards.append(weekly_card)

        # Monthly: subscription credit pool, total + coding-specific variants.
        balance = stats_data.get("subscriptionBalance") or {}
        monthly_total = self._card_from_ratio(
            {
                "used_ratio": balance.get("amountUsedRatio"),
                "reset_time": balance.get("expireTime"),
            },
            "monthly",
            input_source,
            label="Monthly Total",
            variant="total",
        )
        if monthly_total:
            cards.append(monthly_total)

        monthly_code = self._monthly_code_card(
            {
                "used_ratio": balance.get("kimiCodeUsedRatio"),
                "reset_time": balance.get("expireTime"),
            },
            {"used_ratio": balance.get("amountUsedRatio")},
            input_source,
        )
        if monthly_code:
            cards.append(monthly_code)

        return (
            cards
            if cards
            else [error_card("Kimi Coding", "🌙", "No Quota Data", error_type="parse_error")]
        )

    # ------------------------------------------------------------------
    # Inactive-pool suppression helpers
    # ------------------------------------------------------------------

    def _monthly_code_card(
        self,
        code_pool: dict[str, Any] | None,
        total_pool: dict[str, Any] | None,
        input_source: str,
    ) -> dict[str, Any] | None:
        """Monthly "code" variant card — shared by the api and web paths so the
        vestigial-pool suppression can't diverge between them. Returns None
        when the pool is absent or vestigial (see _code_pool_vestigial)."""
        card = self._card_from_ratio(
            code_pool, "monthly", input_source, label="Monthly Code", variant="code"
        )
        if card and self._code_pool_vestigial(
            self._ratio_value((total_pool or {}).get("used_ratio")),
            self._ratio_value((code_pool or {}).get("used_ratio")),
        ):
            # V2 plans report the code pool but coding draws from the total
            # pool — a permanently-0% card is noise. See module docstring.
            return None
        return card

    @staticmethod
    def _ratio_value(raw: Any) -> float | None:
        """Coerce a used_ratio-ish value to a non-negative float; None when
        absent, unparseable, or negative."""
        if raw is None:
            return None
        try:
            ratio = float(raw)
        except (ValueError, TypeError):
            return None
        return ratio if ratio >= 0 else None

    @staticmethod
    def _code_pool_vestigial(total_ratio: float | None, code_ratio: float | None) -> bool:
        """True when the monthly "code" pool is vestigial: the total pool has
        accrued usage but the code pool sits at exactly 0 — proof coding draws
        from the total pool. Both at 0 (fresh month) is ambiguous, so the card
        stays until usage disambiguates.

        Trade-off: on a plan with a REAL separate code pool, this misfires at
        month boundaries — the moment the total pool accrues before any code
        usage, the genuine code card hides until code usage appears."""
        return total_ratio is not None and total_ratio > 0 and code_ratio == 0

    # ------------------------------------------------------------------
    # Card builders
    # ------------------------------------------------------------------

    @staticmethod
    def _detail_value(detail: dict[str, Any], *keys: str) -> Any:
        """First present value among resetTime/resetAt/reset_time/reset_at-style aliases."""
        for key in keys:
            if detail.get(key) is not None:
                return detail[key]
        return None

    def _card_from_detail(
        self,
        detail: dict[str, Any] | None,
        window_type: str,
        input_source: str,
        icon: str = "🌙",
        label: str = "Quota",
        variant: str | None = None,
        data_source: str = "web",
    ) -> dict[str, Any] | None:
        """Count-based card from a {limit, used, remaining, resetTime} detail."""
        if not detail:
            return None
        try:
            limit = int(float(detail.get("limit") or 0))
            if limit <= 0:
                return None
            remaining_raw = detail.get("remaining")
            used_raw = detail.get("used")
            if used_raw is not None:
                used = int(float(used_raw))
            elif remaining_raw is not None:
                used = limit - int(float(remaining_raw))
            else:
                used = 0
            remaining = int(float(remaining_raw)) if remaining_raw is not None else limit - used
            pct_used = used / limit * 100

            reset_dt, reset_delta = self._parse_reset(
                self._detail_value(detail, "resetTime", "resetAt", "reset_time", "reset_at")
            )
            warn = 70 if window_type == "session" else 80

            card = {
                "service_name": "Kimi Coding",
                "window_type": window_type,
                "icon": icon,
                "remaining": f"{remaining}",
                "unit": f"{limit} req",
                "reset": reset_delta,
                "health": (
                    "good" if pct_used < 50 else "warning" if pct_used < warn else "critical"
                ),
                "pace": "Stable" if pct_used < 50 else "High" if pct_used < 80 else "Critical",
                "detail": f"{used} used · {label}",
                "used_value": float(used),
                "limit_value": float(limit),
                "pct_used": pct_used,
                "is_unlimited": False,
                "unit_type": "requests",
                "reset_at": reset_dt.isoformat() if reset_dt else None,
                "data_source": data_source,
                "input_source": input_source,
                "usage_url": self.USAGE_URL,
                "updated_at": datetime.now(UTC).isoformat(),
            }
            if variant:
                card["variant"] = variant
            return card
        except (ValueError, TypeError):
            return None

    def _card_from_ratio(
        self,
        pool: dict[str, Any] | None,
        window_type: str,
        input_source: str,
        icon: str = "🌙",
        label: str = "Quota",
        variant: str | None = None,
        data_source: str = "web",
    ) -> dict[str, Any] | None:
        """Ratio-based card ({used_ratio, reset_time}) — percentages only."""
        if not pool:
            return None
        if pool.get("used_ratio") is None:
            return None
        try:
            ratio = float(pool.get("used_ratio") or 0)
        except (ValueError, TypeError):
            return None
        if ratio < 0:
            return None

        pct_used = min(1.0, ratio) * 100
        reset_dt, reset_delta = self._parse_reset(
            self._detail_value(pool, "reset_time", "resetTime", "reset_at", "resetAt")
        )
        warn = 70 if window_type == "session" else 80

        card: dict[str, Any] = {
            "service_name": "Kimi Coding",
            "window_type": window_type,
            "icon": icon,
            "remaining": f"{100 - pct_used:.1f}%",
            "unit": "%",
            "reset": reset_delta,
            "health": "good" if pct_used < 50 else "warning" if pct_used < warn else "critical",
            "pace": "Stable" if pct_used < 50 else "High" if pct_used < 80 else "Critical",
            "detail": f"{pct_used:.1f}% used · {label}",
            "pct_used": pct_used,
            "used_value": None,
            "limit_value": None,
            "is_unlimited": False,
            "unit_type": "percent",
            "reset_at": reset_dt.isoformat() if reset_dt else None,
            "data_source": data_source,
            "input_source": input_source,
            "usage_url": self.USAGE_URL,
            "updated_at": datetime.now(UTC).isoformat(),
        }
        if variant:
            card["variant"] = variant
        return card

    def _parse_reset(self, reset_raw: Any) -> tuple[datetime | None, str]:
        """Tolerant reset parsing: ISO string or epoch seconds -> (dt, human delta)."""
        if reset_raw is None:
            return None, "Unknown"
        if isinstance(reset_raw, int | float):
            try:
                dt = datetime.fromtimestamp(float(reset_raw), tz=UTC)
            except (OverflowError, OSError, ValueError):
                return None, "Unknown"
            return dt, human_delta(dt)
        raw_str = str(reset_raw)
        # Numeric strings are epoch seconds too (e.g. "1750000000"); ISO
        # strings never parse as float, so try epoch before ISO.
        try:
            dt = datetime.fromtimestamp(float(raw_str), tz=UTC)
            return dt, human_delta(dt)
        except (OverflowError, OSError, ValueError):
            pass
        try:
            dt = parse_iso8601_utc(raw_str)
            return dt, human_delta(dt)
        except (ValueError, TypeError):
            logger.debug("Failed to parse Kimi reset time %r", reset_raw, exc_info=True)
            return None, "Unknown"
