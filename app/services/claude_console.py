"""Claude Console request and balance primitives.

Shared by the Console collector and :mod:`app.services.claude_verification`,
so that neither has to import the other to get them.
"""

import math
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from app.core.date_utils import parse_iso8601_utc
from app.core.utils import HealthCalculator

CONSOLE_URL = "https://platform.claude.com"


class ConsoleAPIError(Exception):
    """A sanitized upstream failure safe to display without leaking credentials."""

    def __init__(self, message: str, error_type: str, status_code: int = 502):
        super().__init__(message)
        self.error_type = error_type
        self.status_code = status_code
        self.retry_after = 300.0


def console_headers(cookie: str) -> dict[str, str]:
    value = cookie.strip()
    if not value or "\r" in value or "\n" in value:
        raise ConsoleAPIError("Enter a Console session cookie", "missing_config", 422)
    return {
        "Cookie": value if "=" in value else f"sessionKey={value}",
        "Accept": "application/json",
        "User-Agent": "Mozilla/5.0",
        "Origin": CONSOLE_URL,
        "Referer": f"{CONSOLE_URL}/settings/billing",
    }


def _amount(value: Any, exponent: Any = 2) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float | str):
        raise ValueError("Invalid credit amount")
    if isinstance(exponent, bool) or not isinstance(exponent, int) or not 0 <= exponent <= 6:
        raise ValueError("Invalid credit exponent")
    try:
        amount = Decimal(str(value)) / (Decimal(10) ** exponent)
    except InvalidOperation as exc:
        raise ValueError("Invalid credit amount") from exc
    result = float(amount)
    if not math.isfinite(result):
        raise ValueError("Invalid credit amount")
    return result


def _money(data: dict[str, Any], nested: str, legacy: str) -> float:
    value = data.get(nested)
    if isinstance(value, dict):
        for kind in ("money", "credits"):
            part = value.get(kind)
            if isinstance(part, dict):
                return _amount(part.get("amount_minor"), part.get("exponent", 2))
    return _amount(data.get(legacy))


def parse_console_balance(data: Any, *, now: datetime | None = None) -> dict[str, Any]:
    """Keep the upstream total authoritative; tranches explain, never increase it."""
    if not isinstance(data, dict):
        raise ValueError("Invalid Console balance")
    now = now or datetime.now(UTC)
    currency = data.get("currency")
    if not isinstance(currency, str) or len(currency) != 3 or not currency.isalpha():
        raise ValueError("Missing Console currency")
    currency = currency.upper()
    total = _money(data, "balance", "amount")
    breakdown: list[dict[str, Any]] = []
    for key, default_kind in (("tranches", "purchased"), ("promo_tranches", "promotion")):
        tranches = data.get(key, [])
        if not isinstance(tranches, list):
            raise ValueError("Invalid Console credit grants")
        for tranche in tranches:
            if not isinstance(tranche, dict):
                raise ValueError("Invalid Console credit grant")
            expires = tranche.get("expires_at")
            expiry = None
            if expires:
                expiry = parse_iso8601_utc(expires)
                if expiry is None:
                    raise ValueError("Invalid credit expiry")
                if expiry <= now:
                    continue
            remaining = _money(tranche, "remaining", "remaining_amount_minor_units")
            granted = (
                _money(tranche, "granted", "granted_amount_minor_units")
                if tranche.get("granted") is not None
                or tranche.get("granted_amount_minor_units") is not None
                else None
            )
            if remaining < 0 or (granted is not None and granted < remaining):
                raise ValueError("Invalid credit grant amounts")
            kind = (
                "subscription"
                if tranche.get("program_id") == "subscription_api_credit"
                else default_kind
            )
            scope = tranche.get("scope") or {}
            products = sorted(
                {
                    item["product"]
                    for item in scope.get("applies_to", [])
                    if isinstance(item, dict) and isinstance(item.get("product"), str)
                }
            )
            breakdown.append(
                {
                    "kind": kind,
                    "label": {
                        "subscription": "Subscription API credits",
                        "purchased": "Purchased credits",
                    }.get(kind, str(tranche.get("name") or "Promotional credits")),
                    "currency": str(tranche.get("currency") or currency).upper(),
                    "remaining_value": remaining,
                    "granted_value": granted,
                    "expires_at": expiry.isoformat() if expiry else None,
                    "products": products,
                }
            )
    symbol = "$" if currency == "USD" else f"{currency} "
    return {
        "service_name": "Claude Console",
        "variant": "Balance",
        "window_type": "rolling",
        "icon": "🟠",
        "remaining": f"{symbol}{total:.2f}",
        "unit": "remaining",
        "unit_type": "currency",
        "currency": currency,
        "reset": "Prepaid",
        "health": HealthCalculator.from_balance(total),
        "pace": "Prepaid balance",
        "detail": "Console balance including purchased and promotional credits",
        "credit_breakdown": breakdown,
        "data_source": "web",
        "usage_url": f"{CONSOLE_URL}/settings/billing",
        "updated_at": now.isoformat(),
    }
