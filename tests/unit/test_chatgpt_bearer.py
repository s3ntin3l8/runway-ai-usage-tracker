"""The bearer exchanged for a ChatGPT session cookie must not outlive that cookie (#1675)."""

from unittest.mock import MagicMock, patch

import httpx
import pytest

from app.services.collectors.chatgpt import ChatGPTCollector
from app.services.token_cache import TokenCache

SOURCE_ID = "config:chatgpt:default"
USAGE = {
    "plan_type": "plus",
    "email": "user@example.com",
    "rate_limit": {"primary_window": {"used_percent": 25.5, "reset_after_seconds": 3600}},
}


def _response(status: int, body: dict) -> MagicMock:
    resp = MagicMock(spec=httpx.Response)
    resp.status_code = status
    resp.headers = {}
    resp.text = ""
    resp.json.return_value = body
    return resp


@pytest.fixture
def chatgpt_api(mock_http_client):
    """A ChatGPT that rejects revoked cookies and their bearers, and records what it saw."""
    revoked: set[str] = set()
    seen: list[str] = []

    def request(_method, url, **kwargs):
        headers = kwargs["headers"]
        if url.endswith("/api/auth/session"):
            cookie = headers["Cookie"].split("=", 1)[1]
            seen.append(f"exchange:{cookie}")
            return _response(200, {} if cookie in revoked else {"accessToken": f"bearer-{cookie}"})
        cookie = headers["Authorization"].removeprefix("Bearer bearer-")
        seen.append(cookie)
        return _response(401, {}) if cookie in revoked else _response(200, USAGE)

    mock_http_client.request.side_effect = request
    return mock_http_client, revoked, seen


@pytest.fixture
def cache():
    fresh_cache = TokenCache()
    with (
        patch.dict("os.environ", {}, clear=True),
        patch("app.services.collectors.chatgpt_oauth.token_cache", fresh_cache),
        patch("app.services.collectors.chatgpt_web.token_cache", fresh_cache),
    ):
        yield fresh_cache


async def _paste(cache, cookie: str) -> None:
    await cache.store(
        "chatgpt",
        {"session_cookie": cookie},
        account_id="default",
        source="config",
        source_id=SOURCE_ID,
    )


async def _poll(cache, collector, client):
    async with cache.using_source("chatgpt", "default", SOURCE_ID):
        return await collector.collect(client)


@pytest.mark.asyncio
@pytest.mark.parametrize("reset", [False, True])
async def test_a_new_cookie_under_the_same_source_is_exchanged(cache, chatgpt_api, reset):
    client, revoked, seen = chatgpt_api
    collector = ChatGPTCollector()
    await _paste(cache, "OLD")
    assert (await _poll(cache, collector, client))[0]["used_value"] == 25.5
    await _poll(cache, collector, client)
    assert seen == ["exchange:OLD", "OLD", "OLD"]

    revoked.add("OLD")
    await _paste(cache, "NEW")
    if reset:
        await collector.reset()
    seen.clear()
    cards = await _poll(cache, collector, client)

    assert seen == ["exchange:NEW", "NEW"]
    assert cards[0]["used_value"] == 25.5


@pytest.mark.asyncio
async def test_an_unpinned_collector_also_follows_the_new_cookie(cache, chatgpt_api):
    client, _revoked, seen = chatgpt_api
    collector = ChatGPTCollector()
    await cache.store("chatgpt", {"session_cookie": "OLD"}, account_id="default", source="config")
    await collector.collect(client)
    await cache.store("chatgpt", {"session_cookie": "NEW"}, account_id="default", source="config")
    seen.clear()
    await collector.collect(client)

    assert seen == ["exchange:NEW", "NEW"]


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [401, 403])
async def test_a_rejected_bearer_is_dropped(cache, mock_http_client, status):
    collector = ChatGPTCollector()
    collector._refreshed_token = "bearer"
    mock_http_client.request.return_value = _response(status, {})

    assert await collector._fetch_api_data(mock_http_client, "bearer", None, "web") == []
    assert collector._refreshed_token is None


@pytest.mark.asyncio
async def test_reset_drops_the_bearer(cache, chatgpt_api):
    client, _revoked, seen = chatgpt_api
    collector = ChatGPTCollector()
    await _paste(cache, "OLD")
    await _poll(cache, collector, client)
    await collector.reset()
    await _poll(cache, collector, client)

    assert seen == ["exchange:OLD", "OLD", "exchange:OLD", "OLD"]
