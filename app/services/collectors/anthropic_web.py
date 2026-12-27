"""
Anthropic (Claude) Web API collector.

Handles:
- Web API collection via Chrome sessionKey cookie
- Response parsing

The statusline.json bridge is a sidecar rule (``file_json_statusline``); the server
never reads it.
"""

import asyncio
import json
import logging
import re
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

import httpx

from app.core.date_utils import parse_iso8601_utc
from app.core.utils import (
    HealthCalculator,
    PaceCalculator,
    error_card,
    http_request_with_retry,
    human_delta,
)
from app.services.account_identity import is_placeholder_label
from app.services.collectors.anthropic_common import (
    ANTHROPIC_WINDOW_NAME_MAP,
    anthropic_limits_from,
    anthropic_model_id_for,
    anthropic_published_number,
    anthropic_published_percent,
    build_anthropic_limit_cards,
    classify_anthropic_window_type,
)
from app.services.collectors.base import BaseCollector
from app.services.token_cache import token_cache

logger = logging.getLogger(__name__)

# Holds references to fire-and-forget tasks so the GC doesn't cancel them mid-run.
_pending_tasks: set[asyncio.Task] = set()


# Type checking only: the mixin is always composed into a collector, so mypy
# reads the shared attributes from BaseCollector. At runtime it stays a plain class.
if TYPE_CHECKING:
    _MixinBase = BaseCollector
else:
    _MixinBase = object


class AnthropicWebMixin(_MixinBase):
    """
    Mixin providing Web API collection for Anthropic (Claude).
    Intended to be composed into AnthropicCollector.
    """

    web_name_map = ANTHROPIC_WINDOW_NAME_MAP

    # ─────────────────────────────── Web API (cookie path) ───────────────────

    async def _has_web_cookie(self) -> bool:
        """Check if a web cookie is available without making API calls."""
        return (
            await token_cache.get_token(
                "anthropic", "cookie_sessionKey", account_id=self.account_id or "default"
            )
        ) is not None

    async def _get_claude_via_web_api(self, client: httpx.AsyncClient) -> list[dict[str, Any]]:
        """
        Secondary strategy: Fetch Claude quota via Web API using Chrome cookies.

        Extracts the sessionKey cookie from Chrome and calls Claude's web API
        endpoints. Provides the same data quality as OAuth but without a token.

        Endpoints called:
        1. GET /api/organizations — Get organization UUID
        2. GET /api/account — Get tier/plan info (optional)
        3. GET /api/organizations/{orgId}/usage — Get usage quotas
        """
        # Source: token cache — populated by sidecar push or via UI ProviderConfig
        session_key = await token_cache.get_token(
            "anthropic", "cookie_sessionKey", account_id=self.account_id or "default"
        )
        # Fallback to generic UI-provided session_cookie
        if not session_key:
            session_key = await token_cache.get_token(
                "anthropic", "session_cookie", account_id=self.account_id or "default"
            )

        # Final fallback: Check if a session key was accidentally put into the oauth_token field
        if not session_key:
            oauth_token = await token_cache.get_token(
                "anthropic", "oauth_token", account_id=self.account_id or "default"
            )
            if oauth_token and oauth_token.startswith("sk-ant-sid"):
                session_key = oauth_token

        if not session_key:
            logger.debug("No Claude sessionKey cookie found in token cache")
            return []

        from app.services.claude_verification import (
            is_native_claude_source,
            selected_organization,
            subscription_headers,
            verify_collector_cookie,
        )
        from app.services.collectors.anthropic_console import ConsoleAPIError

        native_source = is_native_claude_source("anthropic")
        metadata = token_cache.current_source_metadata("anthropic", self.account_id)
        if native_source or (metadata and metadata.get("sidecar_id")):
            self.current_input_source = "sidecar"
        elif metadata:
            # A source the server holds: pasted in Settings, or the server's own
            # environment session (CLAUDE_SESSION_TOKEN, #724).
            self.current_input_source = (
                "server" if metadata.get("source_type") == "env" else "config"
            )
        if native_source or bool(
            await asyncio.to_thread(selected_organization, "anthropic", self.account_id)
        ):
            if not native_source and not metadata:
                self.current_input_source = "config"
            try:
                verified = await verify_collector_cookie(self, client, "anthropic", session_key)
            except ConsoleAPIError as exc:
                from app.core.utils import error_card

                return [error_card("Claude", "🟠", str(exc), error_type=exc.error_type)]
            if not verified.organization_id or verified.usage is None:
                return []
            return self._parse_web_usage(verified.usage, verified.org_data, verified.account)

        if metadata and metadata.get("source_type") in ("config", "env"):
            # A session the server holds (#1427): it collects from the organization it is
            # bound to, or the only one it can read. Several and no choice publish nothing:
            # the first organization claude.ai lists is not the account's by being first.
            return await self._collect_server_held_session(client, session_key)

        headers = subscription_headers(session_key)

        try:
            # Step 1: Get organization ID
            orgs_resp = await http_request_with_retry(
                client, "GET", "https://claude.ai/api/organizations", headers=headers, timeout=10.0
            )
            if orgs_resp.status_code != 200:
                logger.debug(f"Claude Web API orgs call failed: {orgs_resp.status_code}")
                return []

            orgs_data = orgs_resp.json()
            if not orgs_data or not isinstance(orgs_data, list) or len(orgs_data) == 0:
                logger.debug("No organizations found in Claude Web API response")
                return []

            org = orgs_data[0]
            org_id = org.get("uuid") or org.get("id")
            if not org_id:
                logger.debug("No organization UUID found in response")
                return []

            # Step 2: Get account info for tier/plan
            account_data = None
            try:
                account_resp = await http_request_with_retry(
                    client, "GET", "https://claude.ai/api/account", headers=headers, timeout=10.0
                )
                if account_resp.status_code == 200:
                    raw_acc = account_resp.json()
                    # Handle both single object and list response
                    account_data = (
                        raw_acc[0] if isinstance(raw_acc, list) and len(raw_acc) > 0 else raw_acc
                    )
            except Exception as e:
                logger.debug(f"Could not fetch account info: {e}")

            # Step 3: Get usage data
            usage_resp = await http_request_with_retry(
                client,
                "GET",
                f"https://claude.ai/api/organizations/{org_id}/usage",
                headers=headers,
                timeout=10.0,
            )
            if usage_resp.status_code != 200:
                logger.debug(f"Claude Web API usage call failed: {usage_resp.status_code}")
                return []

            usage_data = usage_resp.json()
            return self._parse_web_usage(usage_data, org, account_data)

        except httpx.HTTPError as e:
            logger.debug("Claude Web API HTTP error: %s", type(e).__name__)
            return []
        except json.JSONDecodeError as e:
            logger.debug(f"Claude Web API JSON decode error: {e}")
            return []
        except Exception as e:
            logger.error(f"Claude Web API collection failed: {e}")
            return []

    async def _collect_server_held_session(
        self, client: httpx.AsyncClient, session_key: str
    ) -> list[dict[str, Any]]:
        from app.core.utils import error_card
        from app.services.claude_verification import verify_claude_cookie
        from app.services.collectors.anthropic_console import ConsoleAPIError

        try:
            verified = await verify_claude_cookie(client, "anthropic", session_key)
        except ConsoleAPIError as exc:
            return [error_card("Claude", "🟠", str(exc), error_type=exc.error_type)]
        if verified.selection_required:
            return [
                error_card(
                    "Claude",
                    "🟠",
                    # Cards carry 40 characters: the account form says why.
                    "Choose an organization in Settings",
                    error_type="missing_config",
                )
            ]
        if not verified.complete and not verified.organization_id:
            # An organization did not answer, so none is proven the account's: say so
            # instead of looking healthy with nothing to show. The next poll retries.
            return [
                error_card(
                    "Claude", "🟠", "Claude answered in part; retrying", error_type="api_error"
                )
            ]
        if not verified.organization_id or verified.usage is None:
            return []
        return self._parse_web_usage(verified.usage, verified.org_data, verified.account)

    def _extract_identity_from_web(
        self, org_data: dict[str, Any] | None, account_data: dict[str, Any] | None = None
    ) -> str:
        """Extract account identity string from Web API organization/account response."""
        from app.services.claude_verification import claude_identity_string

        return claude_identity_string(org_data, account_data)

    def _parse_web_usage(
        self,
        data: dict[str, Any],
        org_data: dict[str, Any] | None = None,
        account_data: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        """The cards a Web API usage payload describes, or an error card.

        A corrupt quota is an error, not a missing one: the account published
        something the collector cannot read, so the card says so -- rather than
        the collector inventing a window out of it.
        """
        try:
            return self._parse_web_api_response(data, org_data, account_data)
        except (ValueError, TypeError, AttributeError, KeyError):
            logger.warning("Claude Web quota could not be read", exc_info=True)
            return [
                error_card("Claude", "🟠", "Unsupported Claude quota", error_type="parse_error")
            ]

    def _parse_web_api_response(  # noqa: PLR0915 — known-debt: provider response shape, splits poorly
        self,
        data: dict[str, Any],
        org_data: dict[str, Any] | None = None,
        account_data: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        """Parse Web API response into standardized quota cards."""
        results = []

        identity_str = (
            self._extract_identity_from_web(org_data, account_data)
            if org_data or account_data
            else ""
        )
        identity_suffix = f" | {identity_str}" if identity_str else ""
        # The account's *name* is what a human reads. The identity string may
        # carry the "org: " marker that tells an organization-scoped identity
        # apart from a member's email; a name is not a marker.
        from app.services.claude_verification import claude_account_label

        name_str = (
            claude_account_label(self.PROVIDER_ID, org_data, account_data)
            if org_data or account_data
            else ""
        )

        # Identity Promotion: sync discovered email/name back to the token cache metadata
        if identity_str and hasattr(self, "account_id"):
            # The organization name is a useful display label, but only an
            # authenticated email is a stable account identity. The current
            # source was selected by CollectorManager, so this API response
            # belongs to that exact credential bundle.
            if "@" in identity_str:
                from app.services.collectors.base import normalize_account_id

                self.verified_identity = normalize_account_id(identity_str)
            if "@" in identity_str and (
                not self.account_id or self.account_id.lower() == "default"
            ):
                from app.services.collectors.base import normalize_account_id

                self.account_id = normalize_account_id(identity_str)
            if self.account_id:
                task = asyncio.create_task(
                    token_cache.update_account_metadata("anthropic", self.account_id, name=name_str)
                )
                _pending_tasks.add(task)
                task.add_done_callback(_pending_tasks.discard)
            if is_placeholder_label(self.account_label):
                # A name the operator chose is theirs: never overwrite it.
                self.account_label = name_str

        # Tier discovery - use regex to extract pro/max/team and multiplier (e.g. 5x)
        # Check both account_data and org_data for rate_limit_tier
        tier = None
        raw_tier = None
        if account_data:
            raw_tier = account_data.get("rate_limit_tier") or account_data.get("rate_tier_limit")
        if not raw_tier and org_data:
            raw_tier = org_data.get("rate_limit_tier") or org_data.get("rate_tier_limit")

        if raw_tier:
            # Match pro/max/team/free followed by optional multiplier like 5x or 20x
            match = re.search(r"(pro|max|team|free)[\s_]*(\d+x)?", raw_tier.lower())
            if match:
                base = match.group(1).capitalize()
                mult = match.group(2)
                tier = f"{base} {mult}" if mult else base

        if not tier:
            # Fallback to older plan detection fields
            plan = ""
            if account_data:
                plan = (
                    account_data.get("plan")
                    or account_data.get("account_type")
                    or account_data.get("subscription")
                    or ""
                )
            if not plan and org_data:
                plan = (
                    org_data.get("plan")
                    or org_data.get("subscription")
                    or org_data.get("account_type")
                    or org_data.get("membership", {}).get("billing_type")
                    or ""
                )
            tier = plan.capitalize() if plan else None

        # extra_usage has a different shape and is processed separately as extra_data below
        window_map = {k: v for k, v in ANTHROPIC_WINDOW_NAME_MAP.items() if k != "extra_usage"}

        # All known windows — we start with these to ensure order
        all_keys = list(window_map.keys())
        for k in data:
            if k not in all_keys and k not in (
                "account",
                "organization",
                "billing",
                "current_balance",
                "available_balance",
                "balance",
                "credits",
                "extra_usage",
                "overage",
            ):
                all_keys.append(k)

        # Initialize here so balance/extra_data sections below can reference it even when
        # the windows loop produces no results (all window_data keys are None).
        tier_label = f" [{tier}]" if tier else ""

        # Newer Web API response shape: a top-level `limits` array of self-describing
        # window objects (kind/group/percent/severity/scope) that coexists with (and
        # duplicates) the legacy dict-keyed-by-window-name shape. Parse it directly as
        # authoritative instead of the per-key window loop, since the array already
        # supplies session/weekly (and any per-model weekly like a scoped Fable card).
        # A present-but-empty array (partial rollout) falls back to the legacy loop.
        limits = anthropic_limits_from(data)
        if limits is not None:
            results.extend(
                build_anthropic_limit_cards(
                    limits,
                    tier=tier,
                    account_label=name_str,
                    identity_suffix=identity_suffix,
                    data_source=self.DATA_SOURCE_WEB,
                    input_source=getattr(self, "current_input_source", "unknown"),
                    source_label="Web API",
                    usage_url="https://claude.ai/settings/usage",
                    tier_label=tier_label,
                )
            )
        else:
            for api_key in all_keys:
                window_data = data.get(api_key)

                # Skip null results per user request (not active usage limits)
                if window_data is None:
                    continue

                if not isinstance(window_data, dict):
                    continue

                # Web API uses 0-100 scale directly (e.g. 1 means 1%)
                published = anthropic_published_percent(window_data, "utilization", "percentUsed")
                placeholder = published is None
                pct_used = 0.0 if published is None else published

                remaining_pct = 100.0 - pct_used

                reset_at = None
                reset_raw = window_data.get("resets_at") or window_data.get("resetsAt")
                if reset_raw:
                    try:
                        reset_at = parse_iso8601_utc(reset_raw)
                    except (ValueError, TypeError):
                        logger.debug("Failed to parse reset_at in Web API window", exc_info=True)

                w_type = classify_anthropic_window_type(api_key)
                service_name = "Claude"

                card: dict[str, Any] = {
                    "service_name": service_name,
                    "icon": "🟠",
                    "remaining": f"{remaining_pct:.1f}%",
                    "unit": "capacity",
                    "reset": human_delta(reset_at),
                    "health": HealthCalculator.from_percentage(pct_used),
                    "pace": PaceCalculator.estimate_longevity(pct_used, reset_at),
                    "detail": f"{pct_used:.1f}% used{tier_label} [Web API]{identity_suffix}",
                    "used_value": pct_used,
                    "limit_value": 100.0,
                    "is_unlimited": False,
                    "unit_type": "percent",
                    "window_type": w_type,
                    "model_id": anthropic_model_id_for(api_key),
                    "reset_at": reset_at.isoformat() if reset_at else None,
                    "data_source": self.DATA_SOURCE_WEB,
                    "input_source": getattr(self, "current_input_source", "unknown"),
                    "tier": tier,
                    "account_label": name_str,
                    "usage_url": "https://claude.ai/settings/usage",
                    "updated_at": datetime.now(UTC).isoformat(),
                }
                if placeholder:
                    # The account published the window but no usable number
                    # in it: the card the collector draws is a placeholder,
                    # not evidence.
                    card["billing_evidence"] = "placeholder"
                results.append(card)

        # 2. Balance / Prepaid Credits (New)
        balance_keys = ["current_balance", "available_balance", "balance", "credits"]
        for b_key in balance_keys:
            bal_val = data.get(b_key)
            if bal_val is not None:
                try:
                    # A balance the collector cannot read is no balance: the
                    # card is skipped, and a prepaid balance decides nothing
                    # either way. A spend or a limit is different -- it would
                    # decide a billing model -- so a corrupt one is an error.
                    bal = anthropic_published_number(bal_val, b_key)
                    results.append(
                        {
                            "service_name": "Claude",
                            "variant": "Balance",
                            "icon": "💰",
                            "remaining": f"${bal:.2f}",
                            "unit": "USD",
                            "reset": "Prepaid",
                            "health": HealthCalculator.from_balance(bal),
                            "pace": "Manual Top-up",
                            "detail": f"Credits: ${bal:.2f}{tier_label} [Web API]{identity_suffix}",
                            "used_value": 0.0,
                            "limit_value": bal,
                            "unit_type": "currency",
                            "window_type": "rolling",
                            # A claude.ai balance says how much credit is left,
                            # not how the account bills: a Claude plan can
                            # carry prepaid credit, so this card decides no
                            # model.
                            "billing_evidence": "prepaid_credit",
                            "data_source": self.DATA_SOURCE_WEB,
                            "input_source": getattr(self, "current_input_source", "unknown"),
                            "tier": tier,
                            "account_label": name_str,
                            "usage_url": "https://claude.ai/settings/usage",
                            "updated_at": datetime.now(UTC).isoformat(),
                        }
                    )
                    # Found a balance, break to avoid duplicates if multiple keys exist
                    break
                except (ValueError, TypeError):
                    logger.debug("Failed to parse balance tier", exc_info=True)

        # 3. Extra usage / overage (Support for credits and spend formats)
        extra_data = data.get("extra_usage") or data.get("overage")
        if extra_data and isinstance(extra_data, dict):
            # Check for new format: is_enabled, monthly_limit (in credits), used_credits
            is_enabled = extra_data.get("is_enabled", True)
            if is_enabled:
                raw_monthly_limit = extra_data.get("monthly_limit")
                raw_used_credits = extra_data.get("used_credits")
                currency_code = extra_data.get("currency", "USD")

                # Format currency symbol/prefix
                c_symbol = (
                    "€"
                    if currency_code == "EUR"
                    else "$"
                    if currency_code == "USD"
                    else f"{currency_code} "
                )

                if raw_monthly_limit is not None and raw_used_credits is not None:
                    # 1 credit = 0.01 currency
                    spend = anthropic_published_number(raw_used_credits, "used_credits") * 0.01
                    limit = anthropic_published_number(raw_monthly_limit, "monthly_limit") * 0.01
                    remaining = max(0.0, limit - spend)

                    results.append(
                        {
                            "service_name": "Claude",
                            "variant": "Extra Usage",
                            "icon": "💰",
                            "remaining": f"{c_symbol}{remaining:.2f}",
                            "unit": currency_code,
                            "reset": "Monthly",
                            "health": HealthCalculator.from_spend(spend, limit),
                            "pace": "Sustainable",
                            "detail": f"{c_symbol}{spend:.2f} / {c_symbol}{limit:.2f}{tier_label} [Web API]{identity_suffix}",
                            "used_value": spend,
                            "limit_value": limit,
                            "unit_type": "currency",
                            "currency": currency_code,
                            "window_type": "monthly",
                            "model_id": None,
                            "data_source": self.DATA_SOURCE_WEB,
                            "input_source": getattr(self, "current_input_source", "unknown"),
                            "tier": tier,
                            "account_label": name_str,
                            "usage_url": "https://claude.ai/settings/usage",
                            "updated_at": datetime.now(UTC).isoformat(),
                        }
                    )
                else:
                    # Fallback to older spend/limit format
                    raw_spend = extra_data.get("spend")
                    raw_limit = extra_data.get("limit")
                    limit = (
                        anthropic_published_number(raw_limit, "limit")
                        if raw_limit is not None
                        else 0.0
                    )
                    if limit > 0:
                        spend = (
                            anthropic_published_number(raw_spend, "spend")
                            if raw_spend is not None
                            else 0.0
                        )
                        remaining = max(0.0, limit - spend)
                        results.append(
                            {
                                "service_name": "Claude",
                                "variant": "Extra Usage",
                                "icon": "💰",
                                "remaining": f"{c_symbol}{remaining:.2f}",
                                "unit": currency_code,
                                "reset": "Monthly",
                                "health": HealthCalculator.from_spend(spend, limit),
                                "pace": "Sustainable",
                                "detail": f"{c_symbol}{spend:.2f} / {c_symbol}{limit:.2f}{tier_label} [Web API]{identity_suffix}",
                                "used_value": spend,
                                "limit_value": limit,
                                "unit_type": "currency",
                                "currency": currency_code,
                                "window_type": "monthly",
                                "model_id": None,
                                "data_source": self.DATA_SOURCE_WEB,
                                "input_source": getattr(self, "current_input_source", "unknown"),
                                "tier": tier,
                                "account_label": name_str,
                                "usage_url": "https://claude.ai/settings/usage",
                                "updated_at": datetime.now(UTC).isoformat(),
                            }
                        )

        return results
