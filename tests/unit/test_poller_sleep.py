import time
from collections import deque
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.services.collector_manager import CollectorManager
from app.services.poller import BackgroundPoller
from app.services.smart_collector import SmartCollector


def _make_cards(used: float, provider="anthropic", account="acc1"):
    return [
        {
            "service_name": "Test",
            "icon": "T",
            "remaining": "50%",
            "unit": "tokens",
            "reset": "monthly",
            "health": "good",
            "pace": "ok",
            "detail": "",
            "provider_id": provider,
            "account_id": account,
            "used_value": used,
            "limit_value": 1000.0,
            "data_source": "oauth",
        }
    ]


def _fresh(provider="anthropic", account="acc1"):
    """The outcome of a collection that just read this account."""
    return [{"provider_id": provider, "state": "complete", "card_accounts": [account]}]


@pytest.mark.asyncio
async def test_interval_unchanged_after_one_poll():
    """One poll with same values doesn't trigger sleep."""
    p = BackgroundPoller(interval_seconds=900)
    cards = _make_cards(100.0)
    with patch("app.services.poller.manager") as mock_mgr, patch("app.services.poller.Session"):
        mock_mgr.collect_all = AsyncMock(return_value=cards)
        mock_mgr.last_collection_outcomes = _fresh()
        await p.poll_now()
    assert p._interval == 900


@pytest.mark.asyncio
async def test_sleep_triggered_after_3_identical_polls():
    """3 consecutive polls with identical values switches to 2-hour interval."""
    p = BackgroundPoller(interval_seconds=900)
    cards = _make_cards(100.0)
    with patch("app.services.poller.manager") as mock_mgr, patch("app.services.poller.Session"):
        mock_mgr.collect_all = AsyncMock(return_value=cards)
        mock_mgr.last_collection_outcomes = _fresh()
        for _ in range(3):
            await p.poll_now()
    assert p._interval == 7200


@pytest.mark.asyncio
async def test_wake_on_changed_value():
    """Changing used_value resets interval to base after sleep."""
    p = BackgroundPoller(interval_seconds=900)
    p._interval = 7200  # simulate sleeping
    # Seed hash deques with old identical values
    p._snapshot_hashes["anthropic:acc1"] = deque([hash((100.0, 1000.0))] * 3, maxlen=3)

    changed_cards = _make_cards(500.0)  # different value
    with patch("app.services.poller.manager") as mock_mgr, patch("app.services.poller.Session"):
        mock_mgr.collect_all = AsyncMock(return_value=changed_cards)
        mock_mgr.last_collection_outcomes = _fresh()
        await p.poll_now()
    assert p._interval == 900


@pytest.mark.asyncio
async def test_cached_cards_excluded_from_sleep_tracking():
    """A cached reading says nothing about activity, whatever its data_source says."""
    collector = MagicMock(
        PROVIDER_ID="anthropic",
        account_id="acc1",
        credential_account_id="acc1",
        is_configured=AsyncMock(return_value=True),
        collect=AsyncMock(return_value=_make_cards(100.0)),
    )
    smart = SmartCollector(collector, "Test", ttl=3600)
    manager = CollectorManager()
    manager.smart_collectors["anthropic:acc1"] = smart
    manager.last_sync_time = time.time()
    p = BackgroundPoller(interval_seconds=900)
    with (
        patch("app.services.poller.manager", manager),
        patch("app.services.poller.Session"),
        patch.object(manager, "_record_source_health", return_value=None),
    ):
        for _ in range(4):
            await p.poll_now()
    await manager.close()

    assert collector.collect.await_count == 1
    assert smart.last_collection_state == "cached"
    assert len(p._snapshot_hashes["anthropic:acc1"]) == 1
    assert p._interval == 900  # no sleep triggered


@pytest.mark.asyncio
async def test_accounts_missing_from_server_outcomes_are_aged_to_stale():
    p = BackgroundPoller(interval_seconds=900)
    with (
        patch("app.services.poller.manager") as mock_mgr,
        patch("app.services.poller.Session") as mock_session,
        patch("app.services.accumulator.mark_latest_usage_source_stale") as mark_stale,
        patch("app.services.poller._missing_collector_reason", return_value="because"),
    ):
        mock_mgr.collect_all = AsyncMock(return_value=[])
        db_session = mock_session.return_value.__enter__.return_value
        db_session.exec.return_value.all.return_value = [("anthropic", "former-account")]

        await p.poll_now()

    mark_stale.assert_called_once_with(
        db_session,
        provider_id="anthropic",
        source_id="server:anthropic",
        account_id="former-account",
        reason="because",
    )


@pytest.mark.asyncio
async def test_wake_resets_interval_and_sets_event():
    """wake() resets interval to base and sets the wake event."""
    p = BackgroundPoller(interval_seconds=900)
    p._interval = 7200  # simulate dormant state

    with patch("app.services.poller.Session"):
        p.wake()

    assert p._interval == p._base_interval
    assert p._wake_event.is_set()


@pytest.mark.asyncio
async def test_all_accounts_must_be_dormant_for_sleep():
    """Sleep only triggers when ALL accounts are dormant."""
    p = BackgroundPoller(interval_seconds=900)
    # acc1 is stable, acc2 is always changing
    call_count = 0

    async def varying_collect():
        nonlocal call_count
        call_count += 1
        return _make_cards(100.0) + [
            {
                "service_name": "Test2",
                "icon": "T",
                "remaining": "50%",
                "unit": "tokens",
                "reset": "monthly",
                "health": "good",
                "pace": "ok",
                "detail": "",
                "provider_id": "openai",
                "account_id": "acc2",
                "used_value": float(call_count * 10),  # always different
                "limit_value": 1000.0,
                "data_source": "oauth",
            }
        ]

    with patch("app.services.poller.manager") as mock_mgr, patch("app.services.poller.Session"):
        mock_mgr.collect_all = varying_collect
        for _ in range(3):
            await p.poll_now()
    assert p._interval == 900  # NOT sleeping — acc2 is always changing


@pytest.mark.asyncio
async def test_failed_outcome_reason_reaches_the_stale_marker():
    p = BackgroundPoller(interval_seconds=900)
    outcome = {
        "provider_id": "xai",
        "account_id": "default",
        "source_id": "server:xai",
        "state": "skipped",
        "reason": "login expired — waiting for its machine to renew it",
    }
    with (
        patch("app.services.poller.manager") as mock_mgr,
        patch("app.services.poller.Session") as mock_session,
        patch("app.services.accumulator.mark_latest_usage_source_stale") as mark_stale,
    ):
        mock_mgr.collect_all = AsyncMock(return_value=[])
        mock_mgr.last_collection_outcomes = [outcome]
        db_session = mock_session.return_value.__enter__.return_value
        db_session.exec.return_value.all.return_value = []

        await p.poll_now()

    kwargs = mark_stale.call_args.kwargs
    assert kwargs["provider_id"] == "xai"
    assert kwargs["reason"] == "login expired — waiting for its machine to renew it"


@pytest.mark.asyncio
async def test_outcome_without_a_reason_passes_none():
    p = BackgroundPoller(interval_seconds=900)
    outcome = {
        "provider_id": "xai",
        "account_id": "default",
        "source_id": "server:xai",
        "state": "failed",
    }
    with (
        patch("app.services.poller.manager") as mock_mgr,
        patch("app.services.poller.Session") as mock_session,
        patch("app.services.accumulator.mark_latest_usage_source_stale") as mark_stale,
    ):
        mock_mgr.collect_all = AsyncMock(return_value=[])
        mock_mgr.last_collection_outcomes = [outcome]
        db_session = mock_session.return_value.__enter__.return_value
        db_session.exec.return_value.all.return_value = []

        await p.poll_now()

    assert mark_stale.call_args.kwargs["reason"] is None
