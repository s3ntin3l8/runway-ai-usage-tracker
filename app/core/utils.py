import asyncio
import base64
import json
import logging
import os
import random
import re
import tempfile
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any
from urllib.parse import urljoin, urlsplit
from zoneinfo import ZoneInfo

import httpx

from app.core.expiry import expiry_seconds

if TYPE_CHECKING:
    from sqlmodel import Session

logger = logging.getLogger(__name__)


# Credential field names shared by server-side redaction and sidecar health
# observations. Keep token-type recognition aligned with the cache's auth keys.
CREDENTIAL_VALUE_KEYS = frozenset(
    {
        "api_key",
        "oauth_token",
        "access_token",
        "refresh_token",
        "id_token",
        "xai_access",
        "xai_refresh",
        "cli_access_token",
        "session_cookie",
        "cookie",
    }
)


# Keys that carry a credential the server can exchange for a fresh access token.
# xAI stores its refresh token as ``xai_refresh``; everyone else uses ``refresh_token``.
REFRESH_CREDENTIAL_KEYS = frozenset({"refresh_token", "xai_refresh"})


def has_refresh_credential(tokens_or_types: Mapping[str, Any] | Iterable[str] | None) -> bool:
    """True when a token bundle (or a list of its token types) holds a refresh credential.

    A mapping counts only if the value is non-empty, so a blank ``refresh_token``
    placeholder doesn't make a credential look rollable. A list of types carries
    no values, so there only key presence can be checked.
    """
    if not tokens_or_types:
        return False
    if isinstance(tokens_or_types, Mapping):
        return any(tokens_or_types.get(key) for key in REFRESH_CREDENTIAL_KEYS)
    return any(key in REFRESH_CREDENTIAL_KEYS for key in tokens_or_types)


_USER_TZ_CACHE_KEY = "user_tz"
_USER_TZ_CACHE_TTL = 60.0  # SystemConfig write path calls cache_clear(), so this is a safety net


def resolve_user_tz(session: "Session") -> ZoneInfo:
    """Resolve the display timezone for period-boundary math.

    Resolution chain (mirrors the frontend ``getUserTz()`` minus browser
    detection): ``SystemConfig.user_timezone`` → ``settings.env_timezone``
    (the ``TZ`` env var) → UTC. Used to anchor "this period" / "yearly"
    cumulative gauges to the user's local calendar instead of UTC.

    Callers hit this multiple times per request (and it's called from every
    dashboard read endpoint), each time issuing a `SELECT SystemConfig` —
    cheap individually, but it adds up across the ~8 queries a home-page load
    fires in parallel. Cached with a short TTL; `system.upsert_app_config`
    calls `cache_clear()` on a timezone write so changes take effect
    immediately rather than waiting out the TTL.
    """
    from app.core.cache import cache_get, cache_set

    cached = cache_get(_USER_TZ_CACHE_KEY)
    if cached is not None:
        return cached

    from sqlmodel import select

    from app.core.config import settings
    from app.models.db import SystemConfig

    cfg = session.exec(select(SystemConfig)).first()
    name = (cfg.user_timezone if cfg else None) or settings.env_timezone
    tz = ZoneInfo("UTC")
    if name:
        try:
            tz = ZoneInfo(name)
        except Exception:
            logger.warning("Invalid user timezone %r — falling back to UTC.", name)
    cache_set(_USER_TZ_CACHE_KEY, tz, _USER_TZ_CACHE_TTL)
    return tz


class IdentityExtractor:
    """Helper for extracting user identity from various sources (JWT, logs, etc.)"""

    @staticmethod
    def extract_jwt_payload(token: str) -> dict[str, Any]:
        """Robustly decode JWT payload without external libraries."""
        try:
            # Strip Bearer prefix if present
            clean_token = token
            if token.lower().startswith("bearer "):
                clean_token = token[7:].strip()

            parts = clean_token.split(".")
            if len(parts) < 2:
                return {}

            payload_b64 = parts[1]
            # Fix padding
            padding = len(payload_b64) % 4
            if padding:
                payload_b64 += "=" * (4 - padding)

            return json.loads(base64.urlsafe_b64decode(payload_b64).decode("utf-8"))
        except Exception:
            return {}

    # Token fields that carry the *access* credential the collector actually
    # sends, in preference order. Their own JWT `exp` is authoritative for that
    # token's life, so it outranks any stored `expiry_date`.
    _ACCESS_TOKEN_KEYS = (
        "oauth_token",
        "access_token",
        "cli_access_token",
        "xai_access",
    )

    @classmethod
    def extract_jwt_exp(cls, token: str) -> float | None:
        """Extract JWT `exp` seconds since epoch, or None.

        Zero is a valid epoch value and represents an already expired token.
        """
        exp = cls.extract_jwt_payload(token).get("exp")
        if exp is None:
            return None
        try:
            return float(exp)
        except (TypeError, ValueError):
            return None

    @classmethod
    def exp_from_tokens(cls, tokens: dict[str, str]) -> float | None:
        """When does this credential expire (seconds since epoch), or None.

        Single source of truth for expiry across the token cache, auto-refresher,
        and Token Health, resolved in this order:

        1. The access token's own JWT `exp`, when the access token *is* a JWT.
           That claim is what the collector sends and what the server checks, so
           it must beat a stored `expiry_date` — which can drift from the token
           it describes and otherwise makes the "Expired" badge disagree with
           what collection actually sees.
        2. `expiry_date` (an epoch timestamp, as written by gemini-cli / Google
           `oauth_creds.json`) for *opaque* access tokens: Google's `ya29.*`
           carries no `exp` claim, so there is nothing JWT-shaped to read.
           The unit is read off the magnitude, so a provider that publishes
           seconds, milliseconds or microseconds is read correctly whichever
           it uses — see `app/core/expiry.py`.
        3. An identity token's `exp` as a last resort. It describes who, not the
           access token, and a Gemini refresh returns no fresh `id_token`, so it
           can be permanently stale — which is why it never outranks
           `expiry_date`.

        Returns None when nothing parseable is present.
        """
        for key in cls._ACCESS_TOKEN_KEYS:
            tok = tokens.get(key)
            if tok:
                exp = cls.extract_jwt_exp(tok)
                if exp is not None:
                    return exp

        expiry = tokens.get("expiry_date")
        if expiry is not None:
            # The unit is read off the magnitude, not off the field name: the
            # writers store an ms epoch today, but a provider that publishes
            # another unit must not be read as 1970.
            seconds = expiry_seconds(expiry)
            if seconds is not None:
                return seconds

        tok = tokens.get("id_token")
        if tok:
            return cls.extract_jwt_exp(tok)
        return None

    @classmethod
    def get_email_from_jwt(cls, token: str) -> str | None:
        """Extract email claim from JWT payload."""
        payload = cls.extract_jwt_payload(token)
        return payload.get("email")

    @classmethod
    def get_client_id_from_jwt(cls, token: str) -> str | None:
        """Extract azp or aud claim from JWT payload."""
        payload = cls.extract_jwt_payload(token)
        return payload.get("azp") or payload.get("aud")

    @classmethod
    def get_openai_account_id_from_jwt(cls, token: str) -> str | None:
        """Extract chatgpt_account_id from OpenAI JWT payload."""
        payload = cls.extract_jwt_payload(token)
        # OpenAI tokens have a custom claim for auth data
        auth_claim = payload.get("https://api.openai.com/auth") or {}
        return auth_claim.get("chatgpt_account_id")

    @staticmethod
    def extract_best_email(emails: list[dict[str, Any]]) -> str | None:
        """
        Standardized logic to extract the 'best' email from a list of provider emails.
        Prioritizes:
        1. Verified, non-noreply email addresses.
        2. Primary email (even if it's a noreply address).
        3. First available email.
        """
        if not emails:
            return None

        # 1. Search for a verified, real (non-noreply) email
        for e in emails:
            email = e.get("email")
            if email and e.get("verified") and "noreply.github.com" not in email:
                return email

        # 2. Fallback: Search for the primary email
        for e in emails:
            if e.get("primary"):
                return e.get("email")

        # 3. Last fallback: just return the first one available
        return emails[0].get("email")


class PaceCalculator:
    @staticmethod
    def estimate_longevity(pct_used: float, reset_at: datetime | None) -> str:
        if pct_used <= 0:
            return "Stable"
        if not reset_at:
            return "Sustainable"
        now = datetime.now(UTC)
        if reset_at.tzinfo is None:
            reset_at = reset_at.replace(tzinfo=UTC)
        time_to_reset = (reset_at - now).total_seconds()
        if time_to_reset <= 0:
            return "Pending Reset"
        remaining_pct = 100 - pct_used
        if remaining_pct <= 0:
            return "Exhausted"
        if remaining_pct < 10:
            return "Fast Burn"
        if remaining_pct < 30:
            return "Moderate Burn"
        return "Sustainable"


def human_delta(target_dt: datetime | None) -> str:
    if not target_dt:
        return "—"
    now = datetime.now(UTC)
    if target_dt.tzinfo is None:
        target_dt = target_dt.replace(tzinfo=UTC)
    diff = target_dt - now
    seconds = int(diff.total_seconds())
    if seconds < 0:
        return "Just now"
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        return f"{seconds // 60}m"
    if seconds < 86400:
        return f"{seconds // 3600}h {(seconds % 3600) // 60}m"
    # NEW: xd yh format for >24h
    days = seconds // 86400
    hours = (seconds % 86400) // 3600
    return f"{days}d {hours}h"


def error_card(
    service: str,
    icon: str,
    message: str,
    error_type: str = "unknown",
    provider_id: str | None = None,
) -> Any:
    from app.models.builder import LimitCardBuilder

    return LimitCardBuilder.error(service, icon, message, error_type, provider_id)


_FAILING_PREFIX = re.compile(r"^⚠ Collection failing(?: \(.*?\))? — ")


def with_failing_prefix(detail: str, reason: str | None) -> str:
    """Prefix *detail* with the collection-failing marker, replacing any earlier one."""
    base = _FAILING_PREFIX.sub("", detail)
    # The strip regexes (here and in webapp/src/lib/quota.ts) end the reason at
    # the first ") — ", so keep the separator out of the reason itself.
    reason = (reason or "").replace(" — ", " - ").strip()
    label = f"⚠ Collection failing ({reason})" if reason else "⚠ Collection failing"
    return f"{label} — {base}"


def is_error_card_dict(card: dict[str, Any] | None) -> bool:
    """Return True if the dictionary represents an error card."""
    if not card:
        return False
    return (
        bool(card.get("error_type"))
        or card.get("data_source") == "error"
        or card.get("remaining") == "ERR"
    )


def extract_token_regex(detail: str, prefix: str) -> str | None:
    """
    Robustly extract a token from a detail string using regex.
    Matches the prefix followed by non-whitespace/separator characters.
    """
    pattern = rf"{re.escape(prefix)}\s*([^\s·\[\]]+)"
    match = re.search(pattern, detail)
    return match.group(1) if match else None


def scrub_log(value: object) -> str:
    """Strip CR/LF from user-controlled values before interpolating into log messages."""
    return str(value).replace("\r", " ").replace("\n", " ")


class HealthCalculator:
    """Standardized logic for determining card health status."""

    @staticmethod
    def from_percentage(pct_used: float) -> str:
        """
        Map percentage used to a health status string.
        Standard thresholds: >=90 (Critical), >=70 (Warning), else Good.
        """
        if pct_used >= 90:
            return "critical"
        if pct_used >= 70:
            return "warning"
        return "good"

    @staticmethod
    def from_remaining(remaining: float, limit: float) -> str:
        """
        Calculate health status from remaining and limit values.
        Returns 'unknown' if limit is 0 or invalid.
        """
        if limit <= 0:
            return "unknown"
        pct_used = ((limit - remaining) / limit) * 100
        return HealthCalculator.from_percentage(pct_used)

    @staticmethod
    def from_spend(spend: float, limit: float) -> str:
        """
        Calculate health based on spend vs limit (for monthly budgets).
        Critical if limit reached, Warning if < $5 remaining.
        """
        if limit <= 0:
            return "good"
        remaining = limit - spend
        if remaining <= 0:
            return "critical"
        if remaining <= 5.0:
            return "warning"
        return "good"

    @staticmethod
    def from_balance(balance: float) -> str:
        """
        Calculate health based on prepaid balance.
        Critical if $0, Warning if <= $5.
        """
        if balance <= 0:
            return "critical"
        if balance <= 5.0:
            return "warning"
        return "good"

    @staticmethod
    def reconcile_residual_health(card: dict[str, Any]) -> bool:
        """Downgrade residual critical/warning health when pct_used disagrees.

        Pre-#293 collectors used health="critical" as a stale marker. After the
        marker moved to `stale`, re-serving that cache (or scrubbing residual
        rows at startup) keeps the baked health forever — and `cardStatus`
        only skips health=critical when a percentage is also known. Recompute
        from the percentage so the card reflects actual quota, not a
        historical flag. Balance cards (no pct_used) keep collector-asserted
        health. Returns True if the card was rewritten.
        """
        pct = card.get("pct_used")
        if not isinstance(pct, (int, float)):
            return False
        expected = HealthCalculator.from_percentage(float(pct))
        health = card.get("health")
        if health in ("critical", "warning") and health != expected:
            card["health"] = expected
            return True
        return False


async def http_request_with_retry(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    max_retries: int = 3,
    initial_delay: float = 0.5,
    retry_on_429: bool = True,
    **kwargs: Any,
) -> httpx.Response:
    """
    Make an HTTP request with exponential backoff retry on 429 (rate limit).
    Respects 'Retry-After' header if present.

    Args:
        client: httpx.AsyncClient instance
        method: HTTP method (get, post, etc.)
        url: Request URL
        max_retries: Maximum number of retries (default: 3)
        initial_delay: Initial backoff delay in seconds (default: 0.5)
        retry_on_429: Whether to retry on 429 (default: True). Set to False
            for token endpoints where the caller manages backoff.
        **kwargs: Additional arguments to pass to the request

    Returns:
        httpx.Response: The successful response or the final failed response
    """
    headers = httpx.Headers(kwargs.get("headers"))
    # Leave all requests without an explicit cookie on httpx's normal path.
    follow_redirects = kwargs.get("follow_redirects")
    manage_redirects = "cookie" in headers and (
        getattr(client, "follow_redirects", False) if follow_redirects is None else follow_redirects
    )
    request_kwargs = dict(kwargs)
    if manage_redirects:
        request_kwargs["follow_redirects"] = False

    async def request_with_retry(request: httpx.Request | None) -> httpx.Response:
        for attempt in range(max_retries):
            try:
                if request is None:
                    response = await client.request(method, url, **request_kwargs)
                else:
                    response = await client.send(request, follow_redirects=False, auth=None)

                # If not rate limited, return immediately
                if response.status_code != 429:
                    return response

                # If retry_on_429 is disabled, return 429 immediately so the
                # caller can inspect Retry-After and apply its own backoff.
                if not retry_on_429:
                    return response

                # If this was the last attempt, return the 429 response
                if attempt == max_retries - 1:
                    logger.warning(
                        f"Rate limited (429) on {method.upper()} {url} after {max_retries} attempts"
                    )
                    return response

                # Calculate backoff: check Retry-After header first, then exponential with jitter
                retry_after = response.headers.get("Retry-After")
                try:
                    if retry_after:
                        if retry_after.isdigit():
                            wait_time = float(retry_after)
                        else:
                            # Handle HTTP-date format (optional but good practice)
                            from email.utils import parsedate_to_datetime

                            retry_date = parsedate_to_datetime(retry_after)
                            wait_time = (retry_date - datetime.now(UTC)).total_seconds()

                        # Add a small buffer
                        wait_time = max(0.1, wait_time + 0.5)
                    else:
                        wait_time = (2**attempt) * initial_delay + random.uniform(
                            0, 0.1 * (2**attempt)
                        )
                except Exception:
                    wait_time = (2**attempt) * initial_delay + random.uniform(0, 0.1 * (2**attempt))

                # CRITICAL: Cap wait time. If it's too long (e.g. 1 hour),
                # don't block the collector task (which now has a 20s timeout).
                if wait_time > 5.0:
                    logger.warning(
                        f"Rate limit wait time too long ({wait_time:.1f}s), aborting retries for {method.upper()} {url}"
                    )
                    return response

                logger.info(
                    f"Rate limited (429) on {method.upper()} {url}, retrying in {wait_time:.2f}s (attempt {attempt + 1}/{max_retries})"
                )
                await asyncio.sleep(wait_time)

            except Exception as e:
                if attempt == max_retries - 1:
                    raise
                # For non-rate-limit errors, log and retry with shorter delay
                logger.warning(f"Request failed on attempt {attempt + 1}: {e}, retrying...")
                await asyncio.sleep(initial_delay * (attempt + 1))

        # This shouldn't be reached but just in case
        raise RuntimeError(f"Max retries ({max_retries}) exceeded for {method.upper()} {url}")

    response = await request_with_retry(None)
    if not manage_redirects:
        return response

    cookie = headers["cookie"]
    history: list[httpx.Response] = []
    original = urlsplit(str(response.request.url))
    while response.next_request is not None:
        if len(history) >= client.max_redirects:
            raise httpx.TooManyRedirects(
                "Exceeded maximum allowed redirects.", request=response.request
            )
        next_request = response.next_request
        current = original
        try:
            # httpx accepts some Location values that urlsplit rejects (``https://x]``).
            target = urlsplit(urljoin(str(response.request.url), response.headers["location"]))
            current_host = current.hostname or ""
            target_host = target.hostname or ""
            same_site = (
                current.scheme in ("http", "https")
                and current.scheme == target.scheme
                and (current.port or (443 if current.scheme == "https" else 80))
                == (target.port or (443 if target.scheme == "https" else 80))
                and bool(current_host)
                and (
                    current_host == target_host
                    or current_host == "www." + target_host
                    or target_host == "www." + current_host
                )
            )
        except ValueError:
            same_site = False
        if not same_site:
            cookie = ""
        elif cookie and "set-cookie" in response.headers:
            # Keep explicitly supplied cookies unless this response replaced them.
            # Only admit response-set names from the jar, not unrelated jar cookies.
            replaced = {
                value.partition(";")[0].partition("=")[0].strip()
                for value in response.headers.get_list("set-cookie")
            }
            original_parts = [part.strip() for part in cookie.split(";")]
            jar_parts = [part.strip() for part in next_request.headers.get("cookie", "").split(";")]
            cookie = "; ".join(
                [part for part in original_parts if part.partition("=")[0].strip() not in replaced]
                + [part for part in jar_parts if part.partition("=")[0].strip() in replaced]
            )
        if cookie:
            next_request.headers["cookie"] = cookie
        else:
            next_request.headers.pop("cookie", None)
        await response.aread()
        history.append(response)
        response = await request_with_retry(next_request)
    response.history = history
    return response


def safe_write_json(path: str, data: dict) -> None:
    """
    Write JSON data to a file atomically using a temporary file and rename.
    This prevents file corruption if the process is interrupted during writing.
    """
    # ensure directory exists
    os.makedirs(os.path.dirname(path), exist_ok=True)

    # Use the same directory for the temp file to ensure os.replace is atomic (same filesystem)
    fd, temp_path = tempfile.mkstemp(
        dir=os.path.dirname(path), prefix="." + os.path.basename(path) + ".tmp"
    )
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, indent=2)
            f.flush()
            os.fsync(f.fileno())  # Ensure data is written to disk

        # Atomic rename
        os.replace(temp_path, path)
    except Exception as e:
        if os.path.exists(temp_path):
            os.remove(temp_path)
        logger.error(f"Failed to write JSON atomically to {path}: {e}")
        raise
