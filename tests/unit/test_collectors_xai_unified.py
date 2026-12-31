"""A unified (Cursor-issued) Grok login, through the collector's real collection path."""

from __future__ import annotations

import base64
import json
import time

import httpx
import pytest

from app.services.collectors import xai_cursor
from app.services.collectors.xai import XaiCollector
from app.services.token_cache import TokenCache


def _jwt(iss: str, exp: float | None = None) -> str:
    def part(obj: dict) -> str:
        return base64.urlsafe_b64encode(json.dumps(obj).encode()).decode().rstrip("=")

    claims = {"iss": iss, "sub": "user-1", "exp": int(exp or time.time() + 3600)}
    return f"{part({'alg': 'none'})}.{part(claims)}.sig"


CURSOR = "https://authentication.cursor.sh"

USAGE = {
    "billingCycleStart": "1798154257766",
    "billingCycleEnd": "1798759057766",
    "planUsage": {
        "autoPercentUsed": 11.657638136511377,
        "totalPercentUsed": 11.657638136511377,
        "remainingBonus": False,
    },
    "spendLimitUsage": {"limitType": "user"},
    "enabled": True,
}

PLAN = {
    "planInfo": {
        "planName": "Premium",
        "price": "",
        "billingCycleEnd": "1800832591352",
        "includedUsagePeriod": "INCLUDED_USAGE_PERIOD_WEEKLY",
        "includedUsageResetsAt": "1798759057766",
    },
    "isMerged": True,
}


@pytest.fixture
def cache(monkeypatch) -> TokenCache:
    fresh = TokenCache()
    monkeypatch.setattr("app.services.collectors.xai.token_cache", fresh)
    return fresh


async def _collect(cache, token: str, handler, **extra):
    seen: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    await cache.store("xai", {"xai_access": token, **extra}, account_id="bob@example.com")
    collector = XaiCollector(account_id="bob@example.com")
    async with httpx.AsyncClient(transport=httpx.MockTransport(record)) as client:
        cards = await collector.collect(client)
    return cards, seen


BOT_BREAKDOWN = {
    "weeklyLimitPpm": {
        "periodStartMs": "1798154257766",
        "periodEndMs": "1798759057766",
        "bySource": [
            {"dayMs": "1798156800000", "source": "GROK_BOT_USAGE_SOURCE_USER", "ppm": 250000}
        ],
        "byBot": [{"dayMs": "1798156800000", "botId": "bot-1", "ppm": 250000}],
    }
}


def _cursor_api(
    usage=USAGE,
    plan=PLAN,
    *,
    usage_status=200,
    plan_status=200,
    breakdown=None,
    breakdown_status=200,
):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/GetCurrentPeriodUsage"):
            return httpx.Response(usage_status, json=usage)
        if request.url.path.endswith("/GetPlanInfo"):
            return httpx.Response(plan_status, json=plan)
        if request.url.path.endswith("/GetGrokBotUsageBreakdown"):
            if breakdown is None:
                return httpx.Response(404)
            return httpx.Response(breakdown_status, json=breakdown)
        return httpx.Response(404)

    return handler


@pytest.mark.asyncio
async def test_builds_the_credits_card_from_the_usage_and_plan(cache):
    token = _jwt(CURSOR)

    cards, seen = await _collect(cache, token, _cursor_api())

    (card,) = cards
    assert card["pct_used"] == pytest.approx(11.657638136511377)
    assert card["window_type"] == "weekly"
    assert card["tier"] == "Premium"
    assert card["reset_at"] == "2026-12-31T23:17:37.766000+00:00"
    assert card["service_name"] == "xAI" and card["unit_type"] == "percent"
    for request in seen:
        assert request.url.host == "api2.cursor.sh"
        assert request.method == "POST" and request.content == b"{}"
        assert request.headers["authorization"] == f"Bearer {token}"
        assert request.headers["connect-protocol-version"] == "1"
        assert "x-xai-token-auth" not in request.headers


@pytest.mark.asyncio
async def test_a_missing_percentage_in_a_valid_period_is_zero(cache):
    usage = {k: v for k, v in USAGE.items() if k != "planUsage"}

    cards, _ = await _collect(cache, _jwt(CURSOR), _cursor_api(usage))

    assert cards[0]["pct_used"] == 0.0


@pytest.mark.asyncio
async def test_an_answer_without_a_period_is_a_parse_error(cache):
    cards, _ = await _collect(cache, _jwt(CURSOR), _cursor_api({}))

    assert [card["error_type"] for card in cards] == ["parse_error"]


@pytest.mark.parametrize("days, window", [(7, "weekly"), (30, "monthly")])
@pytest.mark.asyncio
async def test_without_plan_info_the_window_follows_the_cycle_length(cache, days, window):
    start = 1798154257766
    usage = {**USAGE, "billingCycleEnd": str(start + days * 86_400_000)}

    cards, _ = await _collect(cache, _jwt(CURSOR), _cursor_api(usage, plan_status=500))

    assert cards[0]["window_type"] == window
    assert cards[0]["tier"] is None
    assert cards[0]["pct_used"] > 0


@pytest.mark.parametrize("status", [401, 403])
@pytest.mark.asyncio
async def test_a_refused_login_asks_for_grok_login(cache, status):
    cards, _ = await _collect(cache, _jwt(CURSOR), _cursor_api(usage_status=status))

    assert cards[0]["error_type"] == "auth_failed"
    assert "grok login" in cards[0]["detail"]


@pytest.mark.asyncio
async def test_an_expired_login_is_never_called_or_refreshed(cache, monkeypatch):
    async def refresh(*_args):
        raise AssertionError("a unified login is never refreshed")

    monkeypatch.setattr("app.services.token_refresher.refresh_oauth_token", refresh)

    cards, seen = await _collect(
        cache, _jwt(CURSOR, time.time() - 60), _cursor_api(), xai_refresh="someone-elses"
    )

    assert seen == []
    assert "grok login" in cards[0]["detail"]


@pytest.mark.parametrize("issuer", ["https://auth.x.ai", None])
@pytest.mark.asyncio
async def test_a_token_cursor_did_not_issue_never_reaches_cursor(cache, issuer):
    token = _jwt(issuer) if issuer else "opaque-token"

    _, seen = await _collect(cache, token, lambda _request: httpx.Response(401))

    assert seen
    assert {request.url.host for request in seen} == {"cli-chat-proxy.grok.com"}


@pytest.mark.asyncio
async def test_a_cursor_token_never_reaches_xai(cache):
    _, seen = await _collect(cache, _jwt(CURSOR), lambda _request: httpx.Response(401))

    assert seen
    assert {request.url.host for request in seen} == {"api2.cursor.sh"}


@pytest.mark.parametrize(
    "account, pending", [("default", True), ("bob@example.com", False), ("default", False)]
)
@pytest.mark.asyncio
async def test_get_me_names_only_a_pending_login_by_its_email(cache, account, pending):
    seen: list[str] = []
    usage_api = _cursor_api()

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path.rsplit("/", 1)[-1])
        if seen[-1] == "GetMe":
            assert request.method == "POST"
            me = {"email": "Carol@Example.com", "firstName": "Other", "id": "user-9999"}
            return httpx.Response(200, json=me)
        return usage_api(request)

    await cache.store(
        "xai",
        {"xai_access": _jwt(CURSOR)},
        account_id=account,
        source_id="login",
        source_metadata={"identity_pending": pending},
    )
    async with (
        cache.using_source("xai", account, "login"),
        httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client,
    ):
        collector = XaiCollector(account_id=account)
        (card,) = await collector.collect(client)

    asked = account == "default" and pending
    assert seen.count("GetMe") == int(asked)
    assert collector.account_id == ("carol@example.com" if asked else account)
    assert "Other" not in json.dumps(card) and "user-9999" not in json.dumps(card)


@pytest.mark.asyncio
async def test_builds_a_separate_grok_bot_quota_card(cache):
    token = _jwt(CURSOR)

    cards, seen = await _collect(cache, token, _cursor_api(breakdown=BOT_BREAKDOWN))

    assert len(cards) == 2
    credits, bot = cards
    assert credits.get("variant") is None
    assert bot["service_name"] == "xAI"
    assert bot["variant"] == "Grok Bot"
    assert bot["window_type"] == "weekly"
    assert bot["pct_used"] == pytest.approx(25.0)
    assert bot["detail"] == "Grok Bot credits used"
    assert bot["reset_at"] == credits["reset_at"]
    assert "GetGrokBotUsageBreakdown" in [r.url.path.rsplit("/", 1)[-1] for r in seen]


def test_bot_breakdown_sums_by_source_and_falls_back_to_by_bot():
    by_both = {
        "weeklyLimitPpm": {
            "periodStartMs": "1798154257766",
            "periodEndMs": "1798759057766",
            "bySource": [{"ppm": 150000}, {"ppm": 50000}],
            "byBot": [{"ppm": 999999}],
        }
    }
    quota = xai_cursor.parse_bot_quota(by_both)
    assert quota is not None
    assert quota.pct == pytest.approx(20.0)
    assert quota.window_type == "weekly"

    by_bot_only = {
        "weeklyLimitPpm": {
            "periodStartMs": "1798154257766",
            "periodEndMs": "1798759057766",
            "byBot": [{"ppm": 5000}, {"ppm": 2500}],
        }
    }
    quota = xai_cursor.parse_bot_quota(by_bot_only)
    assert quota is not None
    assert quota.pct == pytest.approx(0.75)


def test_bot_breakdown_cycle_window_follows_the_period_length():
    start = 1798154257766
    month_end = start + 30 * 86_400_000
    body = {
        "billingCyclePpm": {
            "periodStartMs": str(start),
            "periodEndMs": str(month_end),
            "bySource": [{"ppm": 100000}],
        }
    }
    quota = xai_cursor.parse_bot_quota(body)
    assert quota is not None
    assert quota.pct == pytest.approx(10.0)
    assert quota.window_type == "monthly"
    assert quota.end is not None and quota.end.timestamp() == month_end / 1000


def test_a_breakdown_without_splits_is_zero_or_absent():
    empty_period = {
        "weeklyLimitPpm": {
            "periodStartMs": "1798154257766",
            "periodEndMs": "1798759057766",
        }
    }
    quota = xai_cursor.parse_bot_quota(empty_period)
    assert quota is not None and quota.pct == 0.0 and quota.window_type == "weekly"
    assert xai_cursor.parse_bot_quota({}) is None
    assert xai_cursor.parse_bot_quota({"billedCents": {"bySource": []}}) is None


def test_bot_breakdown_prefers_the_shape_that_carries_splits():
    body = {
        "weeklyLimitPpm": {"periodStartMs": "1", "periodEndMs": "2"},
        "billingCyclePpm": {"bySource": [{"ppm": 500000}]},
    }
    quota = xai_cursor.parse_bot_quota(body)
    assert quota is not None
    assert quota.pct == pytest.approx(50.0)
    assert quota.window_type is None
    unusable_entries = {
        "weeklyLimitPpm": {"bySource": [{}]},
        "billingCyclePpm": {"bySource": [{"ppm": 250000}]},
    }
    quota = xai_cursor.parse_bot_quota(unusable_entries)
    assert quota is not None and quota.pct == pytest.approx(25.0)


@pytest.mark.asyncio
async def test_a_bot_breakdown_failure_keeps_the_credits_card(cache):
    cards, _ = await _collect(
        cache,
        _jwt(CURSOR),
        _cursor_api(breakdown=BOT_BREAKDOWN, breakdown_status=500),
    )

    assert len(cards) == 1
    assert cards[0]["pct_used"] == pytest.approx(11.657638136511377)
    assert cards[0].get("error_type") is None


@pytest.mark.parametrize(
    "breakdown, status, complete",
    [
        (BOT_BREAKDOWN, 500, False),
        ({}, 200, True),
        (None, 404, True),
    ],
)
@pytest.mark.asyncio
async def test_bot_breakdown_failure_leaves_the_snapshot_incomplete(
    cache, breakdown, status, complete
):
    usage_api = _cursor_api(breakdown=breakdown, breakdown_status=status)
    await cache.store("xai", {"xai_access": _jwt(CURSOR)}, account_id="bob@example.com")
    collector = XaiCollector(account_id="bob@example.com")
    async with httpx.AsyncClient(transport=httpx.MockTransport(usage_api)) as client:
        cards = await collector.collect(client)

    assert len(cards) == 1
    assert collector.complete_snapshot(cards) is complete


@pytest.mark.parametrize("failure", ["transport", "non-json"])
@pytest.mark.asyncio
async def test_bot_breakdown_transport_and_decode_failures_mark_incomplete(cache, failure):
    usage_api = _cursor_api()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/GetGrokBotUsageBreakdown"):
            if failure == "transport":
                raise httpx.ConnectError("boom", request=request)
            return httpx.Response(200, text="not-json")
        return usage_api(request)

    await cache.store("xai", {"xai_access": _jwt(CURSOR)}, account_id="bob@example.com")
    collector = XaiCollector(account_id="bob@example.com")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        cards = await collector.collect(client)

    assert len(cards) == 1
    assert collector.complete_snapshot(cards) is False
