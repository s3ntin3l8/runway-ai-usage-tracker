import logging
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

import httpx

from app.core.date_utils import parse_iso8601_utc
from app.core.utils import (
    HealthCalculator,
    PaceCalculator,
    error_card,
    http_request_with_retry,
)
from app.services.collectors.oauth_base import OAuthBaseCollector
from app.services.identity_lookup import google_userinfo_email
from app.services.token_cache import token_cache

logger = logging.getLogger(__name__)

# Model display name mapping
MODEL_DISPLAY_NAMES = {
    "gemini-2.5-flash": "Gemini 2.5 Flash",
    "gemini-2.5-flash-lite": "Gemini 2.5 Flash Lite",
    "gemini-2.5-pro": "Gemini 2.5 Pro",
    "gemini-3-flash-preview": "Gemini 3 Flash (Preview)",
    "gemini-3-pro-preview": "Gemini 3 Pro (Preview)",
    "gemini-3.1-flash-lite-preview": "Gemini 3.1 Flash Lite (Preview)",
    "gemini-3.1-pro-preview": "Gemini 3.1 Pro (Preview)",
}


# Type checking only: the mixin is always composed into a collector, so mypy
# reads the shared attributes from OAuthBaseCollector. At runtime it stays a plain class.
if TYPE_CHECKING:
    _MixinBase = OAuthBaseCollector
else:
    _MixinBase = object


class GeminiApiMixin(_MixinBase):
    """Mixin for Gemini Cloud Code API collection."""

    _last_429_backoff_until: datetime | None

    def _map_model_to_class(self, model_name: str) -> str:
        """Map raw model name to card category (pro, flash, flash-lite)."""
        if not model_name:
            return "unknown"
        lower = model_name.lower()
        if "flash-lite" in lower or "gemini-1.5-flash-lite" in lower:
            return "flash-lite"
        if "flash" in lower or "gemini-1.5-flash" in lower:
            return "flash"
        if "pro" in lower or "gemini-1.5-pro" in lower:
            return "pro"
        if "ultra" in lower:
            return "ultra"
        return model_name

    async def _post_with_401_retry(
        self,
        client: httpx.AsyncClient,
        url: str,
        json_body: dict[str, Any],
        state: dict[str, Any],
    ) -> httpx.Response:
        """POST with the bearer token in *state*; on a 401, force-refresh once and retry.

        *state* carries the current token and a one-shot ``refreshed`` flag shared
        across the calls in a single collect, so the refresh happens at most once.
        """
        resp = await http_request_with_retry(
            client,
            "POST",
            url,
            json=json_body,
            headers={"Authorization": f"Bearer {state['token']}"},
            timeout=10,
        )
        if resp.status_code == 401 and not state["refreshed"]:
            state["refreshed"] = True
            fresh = await self._get_valid_token(client, force_refresh=True)
            if fresh and fresh != state["token"]:
                state["token"] = fresh
                resp = await http_request_with_retry(
                    client,
                    "POST",
                    url,
                    json=json_body,
                    headers={"Authorization": f"Bearer {state['token']}"},
                    timeout=10,
                )
        return resp

    async def _resolve_pending_identity(self, client: httpx.AsyncClient) -> None:
        """Learn the Google account of a credential a sidecar couldn't identify.

        Only for the identity-verification run, i.e. when pinned to a source bundle the
        sidecar marked ``identity_pending`` (its id_token carried no email). The email
        becomes this collector's ``account_id``; ``CollectorManager`` then binds it to
        that exact source. Any other Gemini collector keeps the identity it was given.
        """
        if self.account_id and self.account_id.lower() != "default":
            return
        meta = token_cache.current_source_metadata("gemini", self.account_id or "default")
        if not meta or meta.get("identity_pending") is not True:
            return
        token = await self._get_current_token()
        email = await google_userinfo_email(client, token) if token else None
        if email:
            self.account_id = email
            self.account_label = email

    async def _collect_via_api(self, client: httpx.AsyncClient) -> list[dict[str, Any]]:
        """Fetch Gemini quota from Google Cloud Code API."""
        now = datetime.now(UTC)
        backoff_until = getattr(self, "_last_429_backoff_until", None)
        if backoff_until and now < backoff_until:
            wait_rem = (backoff_until - now).total_seconds()
            return [
                error_card(
                    "Gemini",
                    "🔵",
                    f"Rate Limited (429) - Backoff for {wait_rem:.0f}s",
                    error_type="rate_limited",
                )
            ]

        token = await self._get_valid_token(client)
        if not token:
            return []

        # On a 401 (a stale token slipped past the cache freshness guard — e.g. a
        # sidecar re-pushed an expired local token) force one refresh and retry.
        state = {"token": token, "refreshed": False}

        try:
            # 1. Load Code Assist - get project and tier info
            tier_resp = await self._post_with_401_retry(
                client,
                "https://cloudcode-pa.googleapis.com/v1internal:loadCodeAssist",
                {"metadata": {"ideType": "GEMINI_CLI", "pluginType": "GEMINI"}},
                state,
            )

            if tier_resp.status_code == 429:
                retry_after = tier_resp.headers.get("Retry-After")
                wait_sec = float(retry_after) if retry_after and retry_after.isdigit() else 300
                self._last_429_backoff_until = now + timedelta(seconds=wait_sec)
                return [
                    error_card(
                        "Gemini",
                        "🔵",
                        f"Rate Limited (429) - Try in {wait_sec / 60:.0f}m",
                        error_type="rate_limited",
                    )
                ]

            tier_info = tier_resp.json()
            project_id = tier_info.get("cloudaicompanionProject", "")

            # Extract tier
            paid_tier = tier_info.get("paidTier") or {}
            current_tier = tier_info.get("currentTier") or {}
            tier_id_raw = paid_tier.get("id", current_tier.get("id", "unknown"))

            tier_mapping = {
                "g1-pro-tier": "pro",
                "g1-ultra-tier": "ultra",
                "standard-tier": "free",
            }
            tier = tier_mapping.get(tier_id_raw, tier_id_raw if tier_id_raw != "unknown" else None)

            # 2. Retrieve Quota
            quota_resp = await self._post_with_401_retry(
                client,
                "https://cloudcode-pa.googleapis.com/v1internal:retrieveUserQuota",
                {"project": project_id},
                state,
            )

            if quota_resp.status_code == 429:
                retry_after = quota_resp.headers.get("Retry-After")
                wait_sec = float(retry_after) if retry_after and retry_after.isdigit() else 300
                self._last_429_backoff_until = now + timedelta(seconds=wait_sec)
                return [
                    error_card(
                        "Gemini",
                        "🔵",
                        f"Rate Limited (429) - Try in {wait_sec / 60:.0f}m",
                        error_type="rate_limited",
                    )
                ]

            self._last_429_backoff_until = None
            quota_data = quota_resp.json()
            buckets = quota_data.get("buckets", [])

            if not buckets:
                return [
                    error_card("Gemini", "🔵", "No quota buckets returned", error_type="api_error")
                ]

            results: list[dict[str, Any]] = []
            seen_classes = set()

            # Multiple buckets can map to the same model class (e.g. both
            # "gemini-2.5-pro" and "gemini-2.5-pro-preview" → "pro"). The API
            # often returns the preview variant first with a null quotaLimit
            # (fraction-only) and the GA variant later with concrete numbers.
            # Stable-sort so quota-bearing buckets come first; the dedup below
            # then keeps the variant that carries actual numbers.
            buckets = sorted(
                buckets,
                key=lambda b: 0 if b.get("quotaLimit") is not None else 1,
            )

            for bucket in buckets:
                raw_model = bucket.get("modelId", "Unknown")
                model_class = self._map_model_to_class(raw_model)

                if model_class in seen_classes:
                    continue
                seen_classes.add(model_class)

                # Determine display name
                if "flash-lite" in raw_model:
                    display_name = "Gemini Flash Lite"
                elif "flash" in raw_model:
                    display_name = "Gemini Flash"
                elif "pro" in raw_model:
                    display_name = "Gemini Pro"
                else:
                    display_name = MODEL_DISPLAY_NAMES.get(raw_model, raw_model)

                remaining_fraction = bucket.get("remainingFraction", 1.0)
                percent_remaining = int(remaining_fraction * 100)
                percent_used = 100 - percent_remaining

                quota_limit = bucket.get("quotaLimit")
                quota_remaining = bucket.get("quotaRemaining")
                token_type = bucket.get("tokenType", "units").lower()

                reset_at = None
                reset_dt = None
                if "resetTime" in bucket:
                    reset_time = bucket["resetTime"]
                    try:
                        reset_dt = parse_iso8601_utc(reset_time)
                        reset_at = reset_dt.isoformat()
                    except (ValueError, TypeError):
                        logger.debug("Failed to parse resetTime %r", reset_time, exc_info=True)

                health = HealthCalculator.from_percentage(percent_used)
                pace = PaceCalculator.estimate_longevity(percent_used, reset_dt)

                if quota_limit is not None and quota_remaining is not None:
                    detail_text = f"{percent_remaining}% remaining | {quota_remaining:,} / {quota_limit:,} {token_type} left"
                    used_val = float(quota_limit - quota_remaining)
                    limit_val = float(quota_limit)
                else:
                    detail_text = f"{percent_remaining}% remaining | Model: {raw_model}"
                    used_val = float(percent_used)
                    limit_val = 100.0

                results.append(
                    {
                        "service_name": display_name,
                        "icon": "🔵",
                        "remaining": f"{percent_used}%",
                        "unit": "used",
                        "reset_at": reset_at,
                        "health": health,
                        "pace": pace,
                        "detail": detail_text,
                        "used_value": used_val,
                        "limit_value": limit_val,
                        "model_id": model_class,
                        "unit_type": token_type if quota_limit is not None else "percent",
                        "data_source": self.DATA_SOURCE_API,
                        "input_source": getattr(self, "current_input_source", "unknown"),
                        "tier": tier,
                        "usage_url": "https://one.google.com/settings",
                        "updated_at": datetime.now(UTC).isoformat(),
                    }
                )

            results.sort(key=lambda x: int(x["remaining"].rstrip("%")), reverse=True)
            return results

        except Exception as e:
            logger.warning(f"Gemini API collection failed: {e}")
            return []
