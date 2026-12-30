"""
GitHub Copilot quota collector with tier-aware fallback.

Collection Strategy:
1. Primary: GitHub Copilot API endpoint (authenticated with a GitHub token)
   - Calls copilot_internal/user for plan, quota snapshots, and the free-tier
     limited_user_quotas / monthly_quotas
   - Returns cards for: Completions, Chat, Premium Interactions, etc.
   - copilot_internal/v2/token is deliberately NOT called: it only mints a
     short-lived model-proxy token and carries no totals (see #519).

2. No fallback: if copilot_internal/user is unavailable the collector returns
   no cards (or a rate-limited / error card) rather than a proxy metric.

3. Error Handling:
   - Missing token: Returns empty list
   - API errors: Returns error card with first 15 chars of error message

Data Details:
- Free/Limited Tier: limited_user_quotas (e.g., "completions", "chat")
  Includes reset_date for when quotas reset
- Pro/Enterprise: quota_snapshots with individual metrics
  Each snapshot has remaining and entitlement counts
  Computes percentage used and health status

Headers:
- Mimics VS Code Copilot extension to improve API reliability
- Includes editor version and plugin version headers
"""

import asyncio
import logging
from datetime import UTC, datetime
from typing import Any

import httpx

from app.core.date_utils import parse_iso8601_utc
from app.core.utils import (
    HealthCalculator,
    IdentityExtractor,
    PaceCalculator,
    error_card,
    http_request_with_retry,
)
from app.services.account_identity import credential_fingerprint
from app.services.collectors.base import BaseCollector, normalize_account_id
from app.services.credentials.provider import credential_provider
from app.services.token_cache import token_cache

logger = logging.getLogger(__name__)


def _label_matches_account_id(label: str, account_id: str) -> bool:
    """Return True if *label* normalises to the same id as *account_id*.

    Centralises the ``normalize_account_id`` call so both the email-shortcut
    check and the leaked-label guard stay in lockstep if normalisation rules
    ever change (e.g. additional case-folding or whitespace stripping).
    """
    return normalize_account_id(label) == account_id


class GitHubCollector(BaseCollector):
    PROVIDER_ID = "github"
    COMPLETE_SNAPSHOT = True
    DEFAULT_WINDOW_TYPE = "monthly"

    def __init__(self, account_id: str | None = None, account_label: str | None = None):
        """Initialize orchestrator."""
        super().__init__(account_id=account_id, account_label=account_label)
        self._cached_results = None
        self._last_fetch = None
        # What /user said about one token, and a fingerprint of that token.
        self._login: str | None = None
        self._identity: str | None = None
        self._token_fingerprint: str | None = None
        # What this collector took over from that answer, so it can be undone.
        self._pinned_from: tuple[str | None] | None = None
        self._learned_label: str | None = None
        self._cache_ttl = 300  # 5 minutes cache for lighter rate limits

    async def is_configured(self) -> bool:
        """Check if GitHub token is present."""
        return bool(await self._get_token())

    def _fallback_strategies(self) -> list[Any]:
        """Return the fallback strategies for GitHub (None)."""
        return []

    async def _primary_strategy(self, client: httpx.AsyncClient) -> list[dict[str, Any]]:
        """Fetch GitHub Copilot quota with caching."""
        return await self._strategy_api(client)

    async def _error_handler(self) -> list[dict[str, Any]]:
        """Return final error card context when both API and fallback fail."""
        token = await self._get_token()

        if not token:
            return [
                error_card(
                    "GitHub Copilot",
                    "🐙",
                    "Login required to fetch limits",
                    error_type="auth_failed",
                )
            ]

        return [
            error_card(
                "GitHub Copilot", "🐙", "All collection strategies failed", error_type="api_error"
            )
        ]

    async def _strategy_api(self, client: httpx.AsyncClient) -> list[dict[str, Any]]:  # noqa: PLR0915 — known-debt: GitHub API response handling, refactor tracked separately
        """Fetch GitHub Copilot quota with caching."""
        token = await self._get_token()
        if not token:
            logger.warning(
                "GitHub collector: no token resolved for account_id=%r — skipping collection",
                self.account_id or "default",
            )
            return []

        self._bind_to_token(token)

        # Check cache
        now = datetime.now(UTC)
        if self._cached_results is not None and self._last_fetch:
            age = (now - self._last_fetch).total_seconds()
            if age < self._cache_ttl:
                logger.debug("GitHub collector: returning cached results (age=%.0fs)", age)
                self.verified_subject = self._login
                return self._cached_results

        try:
            headers = {
                "Authorization": f"token {token}",
                "X-GitHub-Api-Version": "2025-04-01",
                "Accept": "application/json",
                "Editor-Version": "vscode/1.96.2",
                "Editor-Plugin-Version": "copilot-chat/0.26.7",
                "User-Agent": "GitHubCopilotChat/0.26.7",
            }

            # 1. Fetch User/Quota Info first
            user_resp = await http_request_with_retry(
                client,
                "GET",
                "https://api.github.com/copilot_internal/user",
                headers=headers,
                timeout=10.0,
            )

            user_data = {}

            if user_resp.status_code == 200:
                user_data = user_resp.json()
            elif user_resp.status_code == 429:
                # Pass Retry-After to SmartCollector for centralized backoff
                retry_after = user_resp.headers.get("Retry-After")
                wait_sec = float(retry_after) if retry_after and retry_after.isdigit() else 300
                self.last_retry_after = wait_sec
                logger.warning(f"GitHub API returned 429. Retry-After: {wait_sec}s")
                return [
                    error_card(
                        "GitHub Copilot",
                        "🐙",
                        f"Rate Limited (429) - Try in {wait_sec / 60:.0f}m",
                        error_type="rate_limited",
                    )
                ]

            # Identity: the GitHub *login* is the account_id (stable, always
            # returned by /user regardless of token scopes); the email is only a
            # display label.  Both are cached for the token that read them, so /user
            # is asked again only for another token or after a reset.
            identity = self._identity
            login = self._login

            # A collector spawned for an explicit account already has its
            # account_id; if it also has a label there is nothing left to
            # discover.  A default collector must always hit /user — a label
            # leaked from another provider's token-cache metadata must not
            # short-circuit identity resolution.
            scoped_with_label = bool(
                self.account_id
                and self.account_id not in ("default", "")
                and self.account_label
                and self.account_label.lower() != "default"
            )
            if scoped_with_label and not identity:
                identity = self.account_label

            # A sidecar's credential is also checked against its login before it
            # is published under a tagged account (``collector_github_identity``).
            check_login = (
                not login
                and user_resp.status_code == 200
                and self.current_input_source == "sidecar"
            )
            if check_login or ((not login or not identity) and not scoped_with_label):
                try:
                    # Use clean headers for standard endpoints (avoid futuristic Copilot API version)
                    std_headers = {
                        "Authorization": f"token {token}",
                        "Accept": "application/json",
                        "User-Agent": "Runway-AI-Usage-Tracker",
                    }

                    user_std_resp = await http_request_with_retry(
                        client,
                        "GET",
                        "https://api.github.com/user",
                        headers=std_headers,
                        timeout=10.0,
                    )
                    if user_std_resp.status_code == 200:
                        std_data = user_std_resp.json()
                        login = std_data.get("login") or login
                        # Try email from main profile
                        identity = std_data.get("email")

                        # Try /user/emails for private email addresses
                        if not identity:
                            emails_resp = await http_request_with_retry(
                                client,
                                "GET",
                                "https://api.github.com/user/emails",
                                headers=std_headers,
                                timeout=10.0,
                            )
                            if emails_resp.status_code == 200:
                                emails = emails_resp.json()
                                identity = IdentityExtractor.extract_best_email(emails)

                        # No email anywhere: label with the login/display name.
                        # (Deliberately no local `git config user.email` fallback —
                        # that is the *server host's* identity, not the token's.)
                        if not identity:
                            identity = login or std_data.get("name")
                except Exception as e:
                    logger.debug(f"GitHub /user identity fetch failed: {e}")

            self.verified_subject = login
            if login:
                self._login = login
            if identity:
                self._identity = identity
                # Only update label if it's currently NOT set, empty string, or the placeholder 'Default'
                # This allows clearing the field in settings to revert to auto-discovery.
                # In addition, if this is a default collector whose account_label holds an email that
                # does not match the real discovered identity (e.g. leaked from another provider's
                # token cache), overwrite it so the card and cache metadata use the real identity.
                is_default_collector = not self.account_id or self.account_id in ("default", "")
                leaked_label = bool(
                    is_default_collector
                    and self.account_label
                    and "@" in self.account_label
                    and not _label_matches_account_id(
                        self.account_label, normalize_account_id(identity)
                    )
                )
                if (
                    not self.account_label
                    or self.account_label.lower() == "default"
                    or leaked_label
                ):
                    self.account_label = identity
                    self._learned_label = identity

            # The default collector starts with account_id=None so cards land under
            # "default"; pin it to the authenticated login so the card carries a
            # durable identity.  Never pin to an email.
            if (not self.account_id or self.account_id == "default") and login:
                self._pinned_from = (self.account_id,)
                self.account_id = normalize_account_id(login)

            if self.account_id:
                # Update metadata in cache so it can be used for label fallbacks.
                # Note: We only push to cache if we don't have a specific override already
                # active, to prevent "real" names from clobbering preferred ones in the cache.
                asyncio.create_task(
                    token_cache.update_account_metadata(
                        "github", self.account_id, name=self.account_label
                    )
                )
            cards = self._parse_api_responses(user_resp, user_data)
            logger.info(
                "GitHub collector: API call complete — user_resp=%s cards=%d",
                user_resp.status_code,
                len(cards),
            )
            # Cache results (including empty/error cards) to avoid hammering API
            self._cached_results = cards
            self._last_fetch = now
            return cards
        except Exception as e:
            logger.warning(
                "GitHub Copilot API strategy failed: %s — %s",
                type(e).__name__,
                e,
                exc_info=True,
            )
            err = error_card(
                "GitHub Copilot",
                "🐙",
                f"{type(e).__name__}: {str(e)[:60]}",
                error_type="api_error",
            )
            self._cached_results = [err]
            self._last_fetch = now
            return [err]

    async def reset(self):
        """Reset internal collector state and cache."""
        self.forget_identity()
        logger.info("GitHubCollector internal cache cleared.")

    def forget_identity(self) -> None:
        """Drop everything learned from a token, including the cards it fetched.

        The account id and label taken from it stay until the next fetch
        (``_bind_to_token``), so a poll that fetches nothing still reports its
        outcome under the account whose cards are stored.
        """
        self._cached_results = None
        self._last_fetch = None
        self._login = None
        self._identity = None
        self._token_fingerprint = None

    def _bind_to_token(self, token: str) -> None:
        """Start over unless what is cached was read with this very token."""
        fingerprint = credential_fingerprint(token)
        if fingerprint == self._token_fingerprint:
            return
        self.forget_identity()
        self._token_fingerprint = fingerprint
        if self._pinned_from is not None:
            (self.account_id,) = self._pinned_from
            self._pinned_from = None
        if self._learned_label is not None:
            if self.account_label == self._learned_label:
                self.account_label = None
            self.account_label_cache = self.account_label
            self._learned_label = None

    async def _get_token(self) -> str | None:
        """Internal helper to get token from multiple sources."""
        # Check standard credentials
        creds = await asyncio.to_thread(credential_provider.get_github_data)
        token = creds.get("api_key")

        if token:
            self.current_input_source = getattr(creds, "sources", {}).get("api_key", "server")
            return token

        # Check account-specific token cache
        if self.account_id:
            cache_data = await token_cache.get_with_metadata("github", account_id=self.account_id)
            if cache_data:
                tokens, metadata = cache_data
                source = metadata.get("source") or "sidecar"
                self.current_input_source = (
                    "config" if source in ("config", "manual_config") else "sidecar"
                )
                return tokens.get("api_key")
        return None

    def _parse_api_responses(self, user_resp, user_data) -> list[dict[str, Any]]:
        """Turn the copilot_internal/user response into cards."""
        cards: list[dict[str, Any]] = []
        if user_resp.status_code != 200:
            return cards

        if isinstance(user_data.get("limited_user_quotas"), dict):
            cards.extend(self._parse_limited_quotas(user_data, "• Free Tier"))

        snapshots = user_data.get("quota_snapshots", [])
        plan = user_data.get("copilot_plan", "Individual")
        reset_date_utc = user_data.get("quota_reset_date_utc")
        cards.extend(self._parse_quota_snapshots(snapshots, plan, reset_date_utc))
        return cards

    # Human-readable labels for known quota keys.  Keys not listed here fall
    # back to key.replace("_", " ").title() so new GitHub fields surface automatically.
    _QUOTA_DISPLAY_NAMES: dict[str, str] = {
        "completions": "Completions",
        "chat": "Chat",
        "included_credits": "Included Credits",
        "premium_interactions": "Premium Interactions",
    }

    @staticmethod
    def _parse_reset_date(value: Any) -> datetime | None:
        """Parse an ISO string or Unix epoch (seconds); None if unusable."""
        if isinstance(value, bool) or not value:
            return None
        try:
            if isinstance(value, int | float):
                return datetime.fromtimestamp(value, UTC)
            return parse_iso8601_utc(value)
        except (ValueError, TypeError, AttributeError, OverflowError, OSError) as e:
            logger.debug("Could not parse GitHub reset date %r: %s", value, e)
            return None

    def _parse_limited_quotas(
        self, data: dict[str, Any], detail_context: str
    ) -> list[dict[str, Any]]:
        """Parse limited_user_quotas structure."""
        results = []
        quotas = data["limited_user_quotas"]
        monthly = data.get("monthly_quotas")
        if not isinstance(monthly, dict):
            monthly = {}
        reset_at = self._parse_reset_date(data.get("limited_user_reset_date"))

        # Suppress identity suffix if label already carries the identity info.
        identity_suffix = ""
        if self._identity:
            if (
                not self.account_label
                or self.account_label.lower() == "default"
                or self.account_label == self._identity
            ):
                identity_suffix = f" · {self._identity}"

        for key, val in quotas.items():
            if not isinstance(val, int | float):
                continue
            display = self._QUOTA_DISPLAY_NAMES.get(key, key.replace("_", " ").title())
            # Totals come only from monthly_quotas; never invent one.
            monthly_val = monthly.get(key)
            # One definition of "the total is known" for every field below, so the
            # display text and the numeric fields can never disagree.
            known_total = isinstance(monthly_val, int | float) and not isinstance(monthly_val, bool)
            used_val = monthly_val - val if known_total else 0
            pct_used = (used_val / monthly_val * 100) if known_total and monthly_val > 0 else 0
            pace = PaceCalculator.estimate_longevity(pct_used, reset_at)
            results.append(
                {
                    "service_name": "Copilot",
                    "variant": display,
                    "icon": "🐙",
                    "remaining": f"{val:,}",
                    "unit": (f"/ {monthly_val:,.0f}" if known_total else "remaining"),
                    "reset": reset_at.isoformat() if reset_at else "Unknown",
                    "health": HealthCalculator.from_remaining(val, monthly_val)
                    if known_total
                    else "warning",
                    "pace": pace,
                    "detail": f"{val}/{f'{monthly_val:.0f}' if known_total else '??'} requests left {detail_context}{identity_suffix}",
                    # Unknown total: leave both unset so nothing derives a (fake) 0% used.
                    "used_value": float(used_val) if known_total else None,
                    "limit_value": float(monthly_val) if known_total else None,
                    "is_unlimited": False,
                    "tier": "free",
                    "unit_type": "requests",
                    "reset_at": reset_at.isoformat() if reset_at else None,
                    "data_source": self.DATA_SOURCE_API,
                    "input_source": getattr(self, "current_input_source", "unknown"),
                    "usage_url": "https://github.com/settings/copilot/features",
                    "updated_at": datetime.now(UTC).isoformat(),
                }
            )
        return results

    def _parse_quota_snapshots(
        self, snapshots: list[dict] | dict, plan: str, reset_date_utc: str | None = None
    ) -> list[dict[str, Any]]:
        """Parse quota_snapshots structure.

        GitHub changed this field from a list of dicts (each with a "metric" key)
        to a dict keyed by metric name.  Normalise to a list before processing so
        both shapes work.
        """
        # Normalise new dict format: {"chat": {...}, "completions": {...}}
        if isinstance(snapshots, dict):
            snapshots = [{"metric": k, **v} for k, v in snapshots.items()]

        reset_at = self._parse_reset_date(reset_date_utc)

        results = []
        metric_map = {
            "premium_interactions": "Premium Interactions",
            "chat": "Chat",
            "completions": "Completions",
            "included_credits": "Included Credits",
        }
        tier_map = {"individual": "pro", "business": "team", "enterprise": "enterprise"}
        tier_name = tier_map.get(plan.lower(), plan.lower()) if plan else None

        for snap in snapshots:
            # Skip metrics not available on this plan (has_quota absent → assume present)
            if not snap.get("has_quota", True):
                continue

            metric_raw = snap.get("metric", "unknown")
            metric = metric_map.get(metric_raw, metric_raw.replace("_", " ").title())
            rem = snap.get("remaining")
            ent = snap.get("entitlement")

            if rem is not None and ent is not None and ent > 0:
                used_val = ent - rem
                # ent > 0 is guaranteed by the guard above — no zero-division guard needed.
                pct_used = used_val / ent * 100
                pace = PaceCalculator.estimate_longevity(pct_used, reset_at)
                results.append(
                    {
                        "service_name": "Copilot",
                        "variant": metric,
                        "window_type": "monthly",
                        "icon": "🐙",
                        "remaining": f"{rem:,}",
                        "unit": f"/ {ent:,}",
                        "reset": reset_at.isoformat() if reset_at else "Unknown",
                        "health": HealthCalculator.from_remaining(rem, ent),
                        "pace": pace,
                        "detail": f"{pct_used:.1f}% used • {plan} [Pro Tier]",
                        "used_value": float(used_val),
                        "limit_value": float(ent),
                        "is_unlimited": snap.get("unlimited", False),
                        "tier": tier_name,
                        "unit_type": "requests",
                        "reset_at": reset_at.isoformat() if reset_at else None,
                        "data_source": self.DATA_SOURCE_API,
                        "input_source": getattr(self, "current_input_source", "unknown"),
                        "usage_url": "https://github.com/settings/copilot/features",
                        "updated_at": datetime.now(UTC).isoformat(),
                    }
                )
        return results
