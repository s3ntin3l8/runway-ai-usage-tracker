"""
xAI (Grok) quota collector.

Collection Strategies:
- ``api`` (PRIMARY): bearer ``Authorization: Bearer <oauth>`` + the
  ``x-xai-token-auth: xai-grok-cli`` header against the Grok CLI-proxy
  billing REST API:
    - ``GET https://cli-chat-proxy.grok.com/v1/billing?format=credits``
      returns the user's current billing period (weekly or monthly),
      ``creditUsagePercent``, on-demand usage, and per-product
      percentages. This is the quota gauge.
    - ``GET https://cli-chat-proxy.grok.com/v1/settings`` returns
      ``subscription_tier_display`` (``SuperGrok`` vs ``SuperGrok Heavy``)
      and identity hints. Best-effort enrichment.

The ``oc_sk_…`` API key surface (https://api.x.ai/v1/…) is *not* the same
auth — it serves the developer API, not the consumer/Grok subscription.
Runway uses the OAuth access token that the opencode CLI stores in
``~/.local/share/opencode/auth.json["xai"]["access"]`` (auto-extracted
by the sidecar). Access tokens are short-lived — a fresh login's JWT carries
a 6-hour ``exp`` (measured ``iat → exp``, 2026-10) — and Runway automatically
refreshes xAI OAuth tokens via ``https://auth.x.ai/oauth2/token`` when a
refresh token (``xai_refresh``) is available. If no refresh token is
present or refresh fails, the collector surfaces an ``auth_required`` card
pointing the operator at the Grok or OpenCode CLI re-login flow.

The CodexBar docs (https://github.com/steipete/CodexBar/blob/main/docs/grok.md)
document a richer fallback chain (``grok agent stdio`` ACP JSON-RPC,
``grok.com`` gRPC-web with WKE keypair, browser cookies). Runway sticks
to the OAuth-bearer CLI-proxy path because the other surfaces require a
local ``grok`` CLI binary or a browser-held WKE keypair the sidecar can't
reasonably obtain. If xAI exposes an HTTP endpoint that proxies
``grok.com`` billing, this collector gains a cookie path the same way
the opencode collector gained one.
"""

import base64
import json
import logging
from datetime import UTC, datetime
from typing import Any

import httpx

from app.core.utils import PaceCalculator, error_card, http_request_with_retry, scrub_log
from app.services.account_identity import EMAIL_RE, canonical_account_id
from app.services.collectors import xai_cursor
from app.services.collectors.base import BaseCollector
from app.services.token_cache import token_cache

logger = logging.getLogger(__name__)


class XaiCollector(BaseCollector):
    PROVIDER_ID = "xai"
    COMPLETE_SNAPSHOT = True
    DEFAULT_WINDOW_TYPE = "weekly"
    CREDENTIALS_KEYED_BY_ACCOUNT_ID = True

    STRATEGIES: dict[str, tuple[str, str] | tuple[str, str, dict]] = {
        "api": ("OAuth bearer (cli-chat-proxy)", "_get_xai_api"),
    }

    CLI_CHAT_PROXY_BASE = "https://cli-chat-proxy.grok.com"
    BILLING_URL = f"{CLI_CHAT_PROXY_BASE}/v1/billing?format=credits"
    SETTINGS_URL = f"{CLI_CHAT_PROXY_BASE}/v1/settings"

    # CodexBar-parity mapping of `currentPeriod.type` -> Runway canonical
    # ``window_type``. ``WEEKLY`` -> ``weekly``, ``MONTHLY`` -> ``monthly``,
    # anything else falls back to ``monthly`` (xAI doesn't publish a 5h
    # rolling window).
    _PERIOD_WINDOW_TYPE: dict[str, str] = {
        "USAGE_PERIOD_TYPE_WEEKLY": "weekly",
        "USAGE_PERIOD_TYPE_MONTHLY": "monthly",
    }

    def __init__(self, account_id: str | None = None, account_label: str | None = None):
        super().__init__(account_id=account_id, account_label=account_label)
        self._last_error_reason: str = "unknown"
        self._plan_tier: str | None = None  # from /v1/settings (best-effort enrichment)
        self.current_input_source = self.INPUT_SOURCE_SERVER

    async def is_configured(self) -> bool:
        """xAI needs an access bearer; refresh-only credentials aren't consumed here."""
        acc = getattr(self, "credential_account_id", None) or self.account_id or "default"
        return bool(await token_cache.get_token("xai", "xai_access", account_id=acc))

    async def _primary_strategy(self, client: httpx.AsyncClient) -> list[dict[str, Any]]:
        return await self._get_xai_api(client)

    def _fallback_strategies(self) -> list[Any]:
        return []

    async def _get_xai_api(self, client: httpx.AsyncClient) -> list[dict[str, Any]]:
        """Bearer OAuth path: ``/v1/billing`` + optional ``/v1/settings``."""
        # A failure path that sets no reason (timeout, 5xx) must not inherit the
        # previous poll's "session expired".
        self._last_error_reason = "unknown"
        account_id = getattr(self, "credential_account_id", None) or self.account_id or "default"
        access = await token_cache.get_token("xai", "xai_access", account_id=account_id)
        cache_data = await token_cache.get_with_metadata("xai", account_id=account_id)
        if cache_data and cache_data[0].get("xai_access") == access:
            source = cache_data[1].get("source")
            if source:
                self.current_input_source = (
                    "config" if source in ("config", "manual_config") else "sidecar"
                )
            else:
                self.current_input_source = self.INPUT_SOURCE_SERVER
        else:
            self.current_input_source = self.INPUT_SOURCE_SERVER
        if not access:
            return []
        access = access.strip() if isinstance(access, str) else access

        # The issuer picks the backend, so a token only reaches the host that
        # issued it. A Cursor login is never refreshed here.
        if xai_cursor.is_cursor_token(access):
            if self._is_expired(access):
                self._last_error_reason = "cursor_login"
                return []
            return await self._get_cursor_usage(client, access)

        # Token-status gate: emit an empty list (no quota cards) when the
        # access JWT is expired; ``BaseCollector.collect`` then runs the
        # ``_error_handler`` which emits the auth_required card. We return
        # ``[]`` here so the dashboard isn't blank — the error message
        # carries the actionable fix.
        if self._is_expired(access):
            refresh_tok = await token_cache.get_token(
                "xai", "xai_refresh", account_id=account_id
            ) or await token_cache.get_token("xai", "refresh_token", account_id=account_id)
            if refresh_tok:
                from app.services.probe_mode import is_probing

                if is_probing():
                    # A probe never refreshes (it would rotate the refresh token): the login
                    # is expired and that is the answer.
                    self._last_error_reason = "renewal_pending"
                    return []
                from app.services.token_cache import server_may_refresh
                from app.services.token_refresher import refresh_oauth_token

                try:
                    cached_tokens = (await token_cache.get(self.PROVIDER_ID, account_id)) or {}
                    if not await server_may_refresh(
                        self.PROVIDER_ID,
                        account_id,
                        cached_tokens,
                        merged_source=cache_data[1].get("source") if cache_data else None,
                    ):
                        # The CLI that owns this login renews it; refreshing here would
                        # rotate its refresh token. Not an auth failure.
                        self._last_error_reason = "renewal_pending"
                        return []
                    new_tokens = await refresh_oauth_token(self.PROVIDER_ID, cached_tokens)
                except Exception as exc:
                    logger.warning("xAI token refresh failed: %s", scrub_log(str(exc)))
                    self._last_error_reason = "invalid_api_key"
                    return []

                try:
                    source_val = cache_data[1].get("source") if cache_data else None
                    cached_source_id = cache_data[1].get("source_id") if cache_data else None
                    await token_cache.store(
                        self.PROVIDER_ID,
                        new_tokens,
                        account_id=account_id,
                        account_label=cache_data[1].get("account_label") if cache_data else None,
                        source=source_val,
                        source_id=cached_source_id,
                    )
                    access = new_tokens.get("xai_access")
                except Exception as exc:
                    logger.error(
                        "xAI token store failed after refresh: %s",
                        scrub_log(str(exc)),
                        exc_info=True,
                    )
                    self._last_error_reason = "api_error"
                    return []
            else:
                self._last_error_reason = "invalid_api_key"
                return []

        if not access or self._is_expired(access):
            self._last_error_reason = "invalid_api_key"
            return []

        headers = {
            "Authorization": f"Bearer {access}",
            "x-xai-token-auth": "xai-grok-cli",
            "Accept": "application/json",
            "User-Agent": "runway-ai-usage-tracker/1.0",
        }

        # Best-effort: plan tier from /v1/settings. Failure here doesn't
        # block quota — we just render the card without a tier badge.
        self._plan_tier = await self._fetch_plan_tier(client, headers)

        try:
            resp = await http_request_with_retry(
                client,
                "GET",
                self.BILLING_URL,
                headers=headers,
                timeout=15.0,
                follow_redirects=True,
            )
        except httpx.TimeoutException as exc:
            logger.warning("xAI billing fetch timed out: %s", scrub_log(str(exc)))
            return []
        except Exception as exc:
            logger.warning("xAI billing fetch failed: %s", scrub_log(str(exc)))
            return []

        if resp.status_code in (401, 403):
            await token_cache.observe_response(resp)
            self._last_error_reason = "invalid_api_key"
            return []
        if resp.status_code != 200:
            return []
        try:
            body = resp.json()
        except Exception:
            self._last_error_reason = "parse_error"
            return []

        cards = self._build_cards_from_billing(body)
        if not cards:
            self._last_error_reason = "parse_error"
        return cards

    async def _get_cursor_usage(
        self, client: httpx.AsyncClient, access: str
    ) -> list[dict[str, Any]]:
        """A unified (Cursor-issued) login: the same allowance, read from Cursor."""
        await self._resolve_pending_identity(client, access)
        try:
            resp = await xai_cursor.post(client, xai_cursor.USAGE_URL, access)
        except Exception as exc:
            logger.warning("Grok usage fetch failed: %s", type(exc).__name__)
            return []
        if resp.status_code in (401, 403):
            await token_cache.observe_response(resp)
            self._last_error_reason = "cursor_login"
            return []
        if resp.status_code != 200:
            return []
        try:
            period = xai_cursor.parse_period(resp.json())
        except ValueError:
            period = None
        if period is None:
            self._last_error_reason = "parse_error"
            return []
        plan = await xai_cursor.fetch_plan(client, access)
        self._plan_tier = plan[0]
        now_iso = datetime.now(UTC).isoformat()
        main_window = plan[1] or period.window_type
        cards = [
            self._build_credits_card(
                pct=period.pct,
                used_label="Credits used",
                window_type=main_window,
                reset_at=period.end,
                now_iso=now_iso,
            )
        ]
        bot_quota, bot_failed = await xai_cursor.fetch_bot_quota(client, access)
        if bot_failed:
            self._request_failed = True
        if bot_quota is not None:
            cards.append(
                self._build_grok_bot_card(
                    bot_quota,
                    fallback_window=main_window,
                    fallback_reset=period.end,
                    now_iso=now_iso,
                )
            )
        return cards

    async def _resolve_pending_identity(self, client: httpx.AsyncClient, access: str) -> None:
        """Learn the account of a unified login a sidecar sent without one.

        Only for the identity-verification run, pinned to a pending source bundle.
        ``CollectorManager`` then binds the email to that exact source. Only the
        email is read from the response; nothing else is kept or logged.
        """
        if self.account_id and self.account_id.lower() != "default":
            return
        meta = token_cache.current_source_metadata("xai", self.account_id or "default")
        if not meta or meta.get("identity_pending") is not True:
            return
        try:
            resp = await xai_cursor.post(client, xai_cursor.ME_URL, access)
            if resp.status_code != 200:
                await token_cache.observe_response(resp)
                return
            body = resp.json()
        except Exception as exc:
            logger.debug("Grok account lookup failed: %s", type(exc).__name__)
            return
        email = body.get("email") if isinstance(body, dict) else None
        if isinstance(email, str) and EMAIL_RE.match(email.strip()):
            self.account_id = canonical_account_id(email)
            self.account_label = self.account_id

    async def _fetch_plan_tier(
        self, client: httpx.AsyncClient, headers: dict[str, str]
    ) -> str | None:
        """Best-effort enrichment: ``GET /v1/settings`` -> ``subscription_tier_display``.

        Never blocks quota — a timeout or 5xx silently degrades the card
        to no tier badge, which is the same as the pre-existing behavior
        for the other collectors' enrichment paths.
        """
        try:
            resp = await http_request_with_retry(
                client,
                "GET",
                self.SETTINGS_URL,
                headers=headers,
                timeout=5.0,
                follow_redirects=True,
            )
            if resp.status_code != 200:
                return None
            body = resp.json()
            if not isinstance(body, dict):
                return None
            tier = body.get("subscription_tier_display")
            return tier.strip() if isinstance(tier, str) and tier.strip() else None
        except Exception:
            return None

    def _build_cards_from_billing(self, body: dict[str, Any]) -> list[dict[str, Any]]:
        """Build the quota card(s) from ``/v1/billing`` ``config`` block.

        Shape (live):

            {
              "config": {
                "currentPeriod": {"type": "USAGE_PERIOD_TYPE_WEEKLY",
                                   "start": "...",
                                   "end":   "..."},
                "creditUsagePercent": 2.0,
                "onDemandCap":  {"val": 0},
                "onDemandUsed": {"val": 0},
                "productUsage": [{"product": "GrokBuild", "usagePercent": 2.0}, ...],
                "isUnifiedBillingUser": true,
                "prepaidBalance": {"val": 0},
                "billingPeriodStart": "...",
                "billingPeriodEnd":   "..."
              }
            }

        ``creditUsagePercent`` is the included-credit gauge. On-demand usage
        is shown as a separate "OnDemand" card when the user has a non-zero
        cap (xAI's "SuperGrok Heavy" plan allows pay-as-you-go overage;
        the proxy surfaces ``onDemandCap.val`` and ``onDemandUsed.val`` as
        microcents).

        The proxy emits proto3-JSON, which drops scalar fields equal to
        their default: a window with no usage yet returns ``currentPeriod``
        but omits ``creditUsagePercent`` (and ``productUsage``) entirely.
        Reading that absence as "0% used" is what keeps the gauge alive
        across a window reset; without it every fresh window would surface
        a ``parse_error`` card instead of quota. ``currentPeriod`` is the
        guard — a response carrying no period at all is not a credits
        answer, so it still fails loudly.
        """
        config = (body or {}).get("config") or {}
        if not isinstance(config, dict):
            return []
        period = config.get("currentPeriod") or {}
        period_type = (period.get("type") or "").strip()
        window_type = self._PERIOD_WINDOW_TYPE.get(period_type, "monthly")
        reset_at = self._parse_iso(period.get("end"))
        now = datetime.now(UTC)
        now_iso = now.isoformat()

        cards: list[dict[str, Any]] = []
        pct = self._percent_or_none(config.get("creditUsagePercent"))
        if pct is None and period:
            pct = 0.0
        if pct is not None:
            cards.append(
                self._build_credits_card(
                    pct=pct,
                    used_label="Credits used",
                    window_type=window_type,
                    reset_at=reset_at,
                    now_iso=now_iso,
                )
            )

        # On-demand card — only when a non-zero cap exists and we have both
        # used and cap values. microcents -> USD via /100_000_000 (parity
        # with the opencode collector).
        on_demand = self._build_on_demand_card(config, window_type, reset_at, now_iso)
        if on_demand:
            cards.append(on_demand)

        if not cards:
            self._last_error_reason = "parse_error"
        return cards

    def _build_on_demand_card(
        self,
        config: dict[str, Any],
        window_type: str,
        reset_at: datetime | None,
        now_iso: str,
    ) -> dict[str, Any] | None:
        cap_raw = (
            (config.get("onDemandCap") or {}).get("val")
            if isinstance(config.get("onDemandCap"), dict)
            else None
        )
        used_raw = (
            (config.get("onDemandUsed") or {}).get("val")
            if isinstance(config.get("onDemandUsed"), dict)
            else None
        )
        if cap_raw is None or used_raw is None:
            return None
        try:
            cap = int(cap_raw)
            used = int(used_raw)
        except (TypeError, ValueError):
            return None
        if cap <= 0:
            return None  # plan has no on-demand; skip the card entirely
        pct = min(100.0, used / cap * 100.0)
        limit_usd = cap / 100_000_000
        used_usd = used / 100_000_000
        return self._build_currency_card(
            pct=pct,
            used_usd=used_usd,
            limit_usd=limit_usd,
            window_type=window_type,
            reset_at=reset_at,
            now_iso=now_iso,
            detail=f"${used_usd:.2f} of ${limit_usd:.2f} on-demand used",
        )

    def _build_grok_bot_card(
        self,
        quota: xai_cursor.BotQuota,
        *,
        fallback_window: str,
        fallback_reset: datetime,
        now_iso: str,
    ) -> dict[str, Any]:
        """A distinct card for Grok Bot's own allowance under the same xAI login."""
        card = self._build_credits_card(
            pct=quota.pct,
            used_label="Grok Bot credits used",
            window_type=quota.window_type or fallback_window,
            reset_at=quota.end or fallback_reset,
            now_iso=now_iso,
        )
        card["variant"] = "Grok Bot"
        return card

    def _build_credits_card(
        self,
        pct: float,
        used_label: str,
        window_type: str,
        reset_at: datetime | None,
        now_iso: str,
    ) -> dict[str, Any]:
        return self._build_card_dict(
            {
                "remaining": f"{max(0.0, 100 - pct):.1f}%",
                "unit": "remaining",
                "pct": pct,
                "used_value": pct,
                "limit_value": 100.0,
                "unit_type": "percent",
                "currency": None,
                "detail": used_label,
                "window_type": window_type,
                "reset_at": reset_at,
                "now_iso": now_iso,
            }
        )

    def _build_currency_card(
        self,
        pct: float,
        used_usd: float,
        limit_usd: float,
        window_type: str,
        reset_at: datetime | None,
        now_iso: str,
        detail: str,
    ) -> dict[str, Any]:
        return self._build_card_dict(
            {
                "remaining": f"${max(0.0, limit_usd - used_usd):.2f}",
                "unit": "on-demand",
                "pct": pct,
                "used_value": used_usd,
                "limit_value": limit_usd,
                "unit_type": "currency",
                "currency": "USD",
                "detail": detail,
                "window_type": window_type,
                "reset_at": reset_at,
                "now_iso": now_iso,
            }
        )

    def _build_card_dict(self, ctx: dict[str, Any]) -> dict[str, Any]:
        """Build the card dict from a context mapping.

        Accepting a dict (rather than keyword args) keeps the function
        signature below the PLR0913 10-arg cap and lets the callers
        express the card shape in one literal — useful when adding new
        window types or metrics in the future.
        """
        pct: float = ctx["pct"]
        reset_at: datetime | None = ctx["reset_at"]
        if pct >= 90:
            health = "critical"
        elif pct >= 70:
            health = "warning"
        else:
            health = "good"
        return {
            "service_name": "xAI",
            "icon": "🤖",
            "remaining": ctx["remaining"],
            "unit": ctx["unit"],
            "reset": PaceCalculator.estimate_longevity(pct, reset_at) if reset_at else "—",
            "health": health,
            "pace": PaceCalculator.estimate_longevity(pct, reset_at) if reset_at else "—",
            "detail": ctx["detail"],
            "used_value": ctx["used_value"],
            "limit_value": ctx["limit_value"],
            "pct_used": pct,
            "is_unlimited": False,
            "unit_type": ctx["unit_type"],
            "currency": ctx["currency"],
            "reset_at": reset_at.isoformat() if reset_at else None,
            "account_label": self.account_label or "",
            "window_type": ctx["window_type"],
            "provider_id": "xai",
            "tier": self._plan_tier,
            "data_source": self.DATA_SOURCE_API,
            "input_source": self.current_input_source,
            "usage_url": "https://grok.com",
            "updated_at": ctx["now_iso"],
        }

    async def _error_handler(self) -> list[dict[str, Any]]:
        reason = self._last_error_reason
        if reason == "invalid_api_key":
            message = "xAI session expired — re-login with the Grok or OpenCode CLI"
            error_type = "auth_failed"
        elif reason == "cursor_login":
            message = "xAI session expired — run `grok login`"
            error_type = "auth_failed"
        elif reason == "renewal_pending":
            message = (
                "xAI token expired; it renews when the Grok/OpenCode CLI next runs on its "
                "machine, or automatically with sidecar --keep-alive"
            )
            error_type = "unknown"
        elif reason == "parse_error":
            message = "xAI quota response could not be parsed."
            error_type = "parse_error"
        else:
            message = "xAI quota collection failed."
            error_type = "unknown"
        return [error_card("xAI", "🤖", message, error_type=error_type)]

    def _is_expired(self, access: str) -> bool:
        """JWT ``exp`` claim check, normalized to seconds by the extractor.
        Returns False when we can't decode (no false positives on malformed
        tokens; we let the real call's 401 surface the failure)."""
        exp_seconds = self._extract_exp_seconds(access)
        if exp_seconds is None:
            return False
        return exp_seconds <= datetime.now(UTC).timestamp()

    @staticmethod
    def _percent_or_none(raw: Any) -> float | None:
        if raw is None:
            return None
        try:
            return float(raw)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _extract_exp_seconds(access: str) -> int | None:
        """Return the JWT expiry as Unix seconds, accepting legacy ms claims."""
        parts = access.split(".")
        if len(parts) < 2:
            return None
        try:

            def pad(s: str) -> str:
                return s + "=" * (-len(s) % 4)

            payload = json.loads(base64.urlsafe_b64decode(pad(parts[1])))
            exp = payload.get("exp")
            if exp is None:
                return None
            exp_value = int(exp)
            return exp_value // 1000 if exp_value > 1e12 else exp_value
        except Exception as exc:
            logger.debug("xAI: failed to decode JWT exp: %s", scrub_log(str(exc)))
            return None

    @staticmethod
    def _parse_iso(s: str | None):
        if not s:
            return None
        try:
            return datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(UTC)
        except Exception:
            return None
