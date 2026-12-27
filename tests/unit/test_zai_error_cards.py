"""zAI says why a quota fetch failed: no key, a rejected key, or an outage (#1657)."""

from __future__ import annotations

from unittest.mock import AsyncMock

import httpx
import pytest

from app.services.collectors.zai import ZaiCollector

GLOBAL, CHINA = ZaiCollector.DEFAULT_ENDPOINTS
REJECTED_BODY = (200, {"code": 401, "success": False})


async def _collect(monkeypatch, replies: dict, key: str | None = "fake"):
    monkeypatch.setattr(ZaiCollector, "_get_current_key", AsyncMock(return_value=key))

    def handler(request):
        status, body = replies[str(request.url)]
        return httpx.Response(status, json=body)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        cards = await ZaiCollector().collect(client)
    assert len(cards) == 1
    return cards[0]["error_type"]


@pytest.mark.parametrize(
    ("first", "second", "expected"),
    [
        ((401, {}), (401, {}), "auth_failed"),
        ((403, {}), (403, {}), "auth_failed"),
        (REJECTED_BODY, REJECTED_BODY, "auth_failed"),
        ((503, {}), (503, {}), "api_error"),
        # The other region refuses every key that is not its own.
        ((503, {}), (401, {}), "api_error"),
        ((401, {}), (503, {}), "api_error"),
    ],
)
async def test_failure_cause(monkeypatch, first, second, expected):
    assert await _collect(monkeypatch, {GLOBAL: first, CHINA: second}) == expected


async def test_missing_key(monkeypatch):
    assert await _collect(monkeypatch, {}, key=None) == "missing_config"
