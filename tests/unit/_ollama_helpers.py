"""Shared helpers for the ollama collector tests."""

from pathlib import Path
from unittest.mock import MagicMock

import httpx


def _balance_body(
    balance: float = 2.5,
    allowance: float = 2.5,
    purchased: float | None = 0.0,
    until: str = "2026-11-12T06:45:12Z",
) -> dict:
    """The `/api/balance` payload of a plan with a monthly credit allowance."""
    body: dict = {
        "included": {
            "balance_usd": balance,
            "allowance_usd": allowance,
            "period": {"from": "2026-10-12T06:45:12Z", "until": until},
        }
    }
    if purchased is not None:
        body["purchased"] = {"balance_usd": purchased}
    return body


def _make_response(body, status=200):
    resp = MagicMock(spec=httpx.Response)
    resp.status_code = status
    resp.json = MagicMock(return_value=body)
    resp.text = str(body)
    return resp


# --- ollama.com/settings fixture (#1287) -----------------------------------

SETTINGS_FIXTURE = Path(__file__).parent.parent / "fixtures" / "ollama-settings-included-usage.html"

FIXTURE_MODELS = [
    "beam",
    "gemma4:31b",
    "gpt-oss:120b",
    "gpt-oss:20b",
    "nemotron-3-super",
    "nemotron-3-ultra",
]

# --- cookie identity from the profile page (#462) --------------------------

PROFILE_FIXTURE = Path(__file__).parent.parent / "fixtures" / "ollama-settings-profile.html"
