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

_PERIOD_WINDOW_TYPE = {
    "INCLUDED_USAGE_PERIOD_WEEKLY": "weekly",
    "INCLUDED_USAGE_PERIOD_MONTHLY": "monthly",
}


@dataclass
class Period:
    pct: float
    end: datetime
    window_type: str  # from the cycle's length; GetPlanInfo overrides it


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
