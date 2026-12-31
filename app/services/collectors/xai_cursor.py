"""Calls and parsing for a unified Grok login, which Cursor issues.

Grok Build 2.x signs in through Cursor; its allowance is read from Cursor's
dashboard service. The host is a constant: the ``api_origin`` in Grok's auth
file is never used as an address.
"""

import base64
import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import quote

import httpx

from app.core.utils import http_request_with_retry

CURSOR_ISSUER = "https://authentication.cursor.sh"
API_BASE = "https://api2.cursor.sh"
_DASHBOARD = f"{API_BASE}/aiserver.v1.DashboardService"
ME_URL = f"{_DASHBOARD}/GetMe"
USAGE_URL = f"{_DASHBOARD}/GetCurrentPeriodUsage"
PLAN_URL = f"{_DASHBOARD}/GetPlanInfo"
GROK_BOT_USAGE_URL = f"{_DASHBOARD}/GetGrokBotUsageBreakdown"

_PERIOD_WINDOW_TYPE = {
    "INCLUDED_USAGE_PERIOD_WEEKLY": "weekly",
    "INCLUDED_USAGE_PERIOD_MONTHLY": "monthly",
}


@dataclass
class Period:
    pct: float
    end: datetime
    window_type: str  # from the cycle's length; GetPlanInfo overrides it


@dataclass
class BotQuota:
    pct: float
    end: datetime | None
    window_type: str | None  # weeklyLimitPpm is weekly; a cycle falls back to its length


def _cursor_claims(token: Any) -> dict[str, Any] | None:
    try:
        payload = str(token).split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except (IndexError, ValueError, KeyError, TypeError):
        return None
    return claims if isinstance(claims, dict) else None


def is_cursor_token(token: Any) -> bool:
    """Whether an access JWT says Cursor issued it. Routing only; nothing trusts it."""
    claims = _cursor_claims(token)
    return claims is not None and str(claims.get("iss", "")).rstrip("/") == CURSOR_ISSUER


def cursor_subject(token: Any) -> str | None:
    """The ``sub`` claim of a Cursor-issued JWT, else None."""
    claims = _cursor_claims(token)
    if claims is None or str(claims.get("iss", "")).rstrip("/") != CURSOR_ISSUER:
        return None
    subject = claims.get("sub")
    return subject if isinstance(subject, str) and subject else None


def session_cookie_header(token: Any) -> str | None:
    """The ``Cookie`` header the dashboard accepts for a Cursor-issued access token.

    The dashboard expects ``WorkosCursorSessionToken=<sub>::<key>``; the key itself is never
    logged or stored. Returns None when the token is not a Cursor login.
    """
    subject = cursor_subject(token)
    if subject is None or not isinstance(token, str) or not token:
        return None
    return "WorkosCursorSessionToken=" + quote(subject, safe="") + "%3A%3A" + quote(token, safe="")


async def post(client: httpx.AsyncClient, url: str, access: str) -> httpx.Response:
    return await http_request_with_retry(
        client,
        "POST",
        url,
        headers={
            "Authorization": f"Bearer {access}",
            "Content-Type": "application/json",
            "Connect-Protocol-Version": "1",
            "User-Agent": "runway-ai-usage-tracker/1.0",
        },
        json={},
        timeout=10.0,
        follow_redirects=False,
    )


def _millis(raw: Any) -> datetime | None:
    """Epoch milliseconds in a string (proto3 JSON renders int64 so)."""
    try:
        return datetime.fromtimestamp(int(raw) / 1000, tz=UTC)
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def parse_period(body: Any) -> Period | None:
    """``GetCurrentPeriodUsage``. Without a period end it is not a usage answer.

    proto3 JSON drops zero values, so a fresh period has no percentage: that is 0.
    """
    if not isinstance(body, dict):
        return None
    end = _millis(body.get("billingCycleEnd"))
    if end is None:
        return None
    usage = body.get("planUsage")
    raw = usage.get("totalPercentUsed") if isinstance(usage, dict) else None
    try:
        pct = 0.0 if raw is None else float(raw)
    except (TypeError, ValueError):
        return None
    start = _millis(body.get("billingCycleStart"))
    weekly = start is not None and end - start <= timedelta(days=8)
    return Period(pct=pct, end=end, window_type="weekly" if weekly else "monthly")


def _ppm_total(splits: dict[str, Any]) -> float:
    """Total ppm from one breakdown dimension (bySource, else byBot)."""
    # bySource and byBot are two groupings of the same usage, so only one is summed.
    for key in ("bySource", "byBot"):
        entries = splits.get(key)
        if not isinstance(entries, list) or not entries:
            continue
        total = 0.0
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            try:
                total += float(entry.get("ppm") or 0.0)
            except (TypeError, ValueError):
                continue
        return total
    return 0.0


def _has_splits(splits: dict[str, Any]) -> bool:
    for key in ("bySource", "byBot"):
        entries = splits.get(key)
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if not isinstance(entry, dict) or entry.get("ppm") is None:
                continue
            try:
                float(entry["ppm"])
            except (TypeError, ValueError):
                continue
            return True
    return False


def _quota_from_splits(splits: dict[str, Any], default_window: str | None) -> BotQuota:
    start = _millis(splits.get("periodStartMs"))
    end = _millis(splits.get("periodEndMs"))
    if default_window is not None:
        window_type = default_window
    elif start is not None and end is not None:
        window_type = "weekly" if end - start <= timedelta(days=8) else "monthly"
    else:
        window_type = None
    ppm = max(0.0, _ppm_total(splits))
    return BotQuota(pct=ppm / 10_000.0, end=end, window_type=window_type)


def parse_bot_quota(body: Any) -> BotQuota | None:
    """Parse a Grok Bot usage breakdown, or None when the response has none.

    The response carries one of two breakdown shapes for the Grok Bot limit:
    weeklyLimitPpm or billingCyclePpm. ppm is per million of the limit, so
    percent is ppm / 10_000. A 200 response without either is not a quota
    answer (not a parse error) — the main credits card is still valid.
    """
    if not isinstance(body, dict):
        return None
    without_splits: BotQuota | None = None
    for field, default_window in (("weeklyLimitPpm", "weekly"), ("billingCyclePpm", None)):
        splits = body.get(field)
        if not isinstance(splits, dict):
            continue
        quota = _quota_from_splits(splits, default_window)
        if _has_splits(splits):
            return quota
        if without_splits is None:
            without_splits = quota
    return without_splits


async def fetch_bot_quota(client: httpx.AsyncClient, access: str) -> tuple[BotQuota | None, bool]:
    """Best effort Grok Bot usage breakdown; never fails the credits card.

    Returns ``(quota, failed)``. A transport error or non-200 is ``failed`` so
    the collector does not report a complete snapshot and retire a stored card;
    a 200 without a breakdown is a valid answer with nothing to show.
    """
    try:
        resp = await post(client, GROK_BOT_USAGE_URL, access)
    except Exception:
        return None, True
    if resp.status_code in (404, 405):
        # The account has no Grok Bot allowance: a valid empty answer, not a
        # transient failure that would pin the whole snapshot incomplete.
        return None, False
    if resp.status_code != 200:
        return None, True
    try:
        return parse_bot_quota(resp.json()), False
    except Exception:
        return None, True


async def fetch_plan(client: httpx.AsyncClient, access: str) -> tuple[str | None, str | None]:
    """Best effort ``(plan name, window type)`` from ``GetPlanInfo``."""
    try:
        resp = await post(client, PLAN_URL, access)
        if resp.status_code != 200:
            return None, None
        info = resp.json()["planInfo"]
        name = info.get("planName")
        return (
            name.strip() if isinstance(name, str) and name.strip() else None,
            _PERIOD_WINDOW_TYPE.get(str(info.get("includedUsagePeriod"))),
        )
    except Exception:
        return None, None
