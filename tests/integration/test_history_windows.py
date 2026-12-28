"""Integration tests for window-first history endpoints."""

import json
from datetime import UTC, datetime, timedelta

import pytest
from sqlmodel import Session, SQLModel, create_engine, select
from sqlmodel.pool import StaticPool

from app.core.date_utils import parse_iso8601_utc
from app.core.db import get_session
from app.main import app
from app.models.db import LatestUsage, QuotaSnapshot, UsageWindow
from app.services.pricing_seed import seed_pricing_table
from tests.fixtures.test_client import TestClient


@pytest.fixture
def session():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as s:
        seed_pricing_table(s)
        app.dependency_overrides[get_session] = lambda: s
        yield s
        app.dependency_overrides.pop(get_session, None)


def _client():
    return TestClient(app)


def _window(
    *,
    provider_id="anthropic",
    account_id="user@example.com",
    window_type="weekly",
    window_start,
    window_end,
    msgs=10,
    tokens_input=100_000,
    tokens_output=50_000,
    tokens_cache_read=0,
    tokens_cache_create=0,
    tokens_reasoning=0,
    cost_usd=1.50,
    limit_value=1_000_000.0,
    pct_used=15.0,
    model_id="",
    sidecar_id="",
    series_model_id="",
    series_variant="",
) -> UsageWindow:
    return UsageWindow(
        provider_id=provider_id,
        account_id=account_id,
        window_type=window_type,
        window_start=window_start,
        window_end=window_end,
        model_id=model_id,
        sidecar_id=sidecar_id,
        series_model_id=series_model_id,
        series_variant=series_variant,
        msgs=msgs,
        tokens_input=tokens_input,
        tokens_output=tokens_output,
        tokens_cache_read=tokens_cache_read,
        tokens_cache_create=tokens_cache_create,
        tokens_reasoning=tokens_reasoning,
        cost_usd=cost_usd,
        limit_value=limit_value,
        pct_used=pct_used,
    )


# ---------------------------------------------------------------------------
# Task 1: QuotaSnapshot model
# ---------------------------------------------------------------------------


def test_quota_snapshot_model_creates(session):
    """QuotaSnapshot can be inserted and retrieved."""
    ts = datetime.now(UTC)
    snap = QuotaSnapshot(
        provider_id="anthropic",
        account_id="user@example.com",
        window_type="weekly",
        model_id="",
        ts=ts,
        pct_used=42.5,
        reset_at=ts + timedelta(days=7),
    )
    session.add(snap)
    session.commit()
    session.refresh(snap)
    assert snap.id is not None
    assert snap.pct_used == 42.5


# ---------------------------------------------------------------------------
# Task 2: record_quota_snapshot / upsert_latest_usage write path
# ---------------------------------------------------------------------------


def test_upsert_latest_usage_creates_quota_snapshot(session):
    """upsert_latest_usage writes a QuotaSnapshot when pct_used is present."""
    from sqlmodel import select

    from app.services.accumulator import upsert_latest_usage

    card = {
        "provider_id": "anthropic",
        "account_id": "user@example.com",
        "window_type": "weekly",
        "model_id": "",
        "pct_used": 55.0,
        "used_value": 550000,
        "limit_value": 1000000,
        "unit_type": "tokens",
        "service_name": "Claude",
        "data_source": "api",
    }
    upsert_latest_usage(session, card)
    session.commit()

    snaps = session.exec(
        select(QuotaSnapshot).where(QuotaSnapshot.provider_id == "anthropic")
    ).all()
    assert len(snaps) == 1
    assert snaps[0].pct_used == 55.0
    assert snaps[0].window_type == "weekly"


def test_upsert_latest_usage_skips_snapshot_when_no_pct_used(session):
    """upsert_latest_usage does NOT write a QuotaSnapshot when pct_used is None."""
    from sqlmodel import select

    from app.services.accumulator import upsert_latest_usage

    card = {
        "provider_id": "anthropic",
        "account_id": "user@example.com",
        "window_type": "session",
        "model_id": "sonnet",
        "service_name": "Claude",
        "data_source": "local",
    }
    upsert_latest_usage(session, card)
    session.commit()

    snaps = session.exec(select(QuotaSnapshot)).all()
    assert len(snaps) == 0


# ---------------------------------------------------------------------------
# Task 3: query_windows
# ---------------------------------------------------------------------------


def test_query_windows_returns_closed_windows(session):
    """query_windows includes closed windows from usage_windows."""
    from app.services.event_query import query_windows

    now = datetime.now(UTC)
    w = _window(
        window_start=now - timedelta(days=14),
        window_end=now - timedelta(days=7),
        pct_used=82.0,
        tokens_input=800_000,
        tokens_output=200_000,
        cost_usd=12.50,
    )
    session.add(w)
    session.commit()

    result = query_windows(session, days=30)
    assert len(result["windows"]) == 1
    row = result["windows"][0]
    assert row["provider_id"] == "anthropic"
    assert row["window_type"] == "weekly"
    assert row["pct_used"] == 82.0
    assert row["is_open"] is False
    assert row["tokens_total"] == 1_000_000
    assert row["cost_usd"] == 12.50


def test_query_windows_respects_days_filter(session):
    """query_windows excludes windows outside the requested day range."""
    from app.services.event_query import query_windows

    now = datetime.now(UTC)
    old = _window(
        window_start=now - timedelta(days=60),
        window_end=now - timedelta(days=53),
    )
    session.add(old)
    session.commit()

    result = query_windows(session, days=30)
    assert len(result["windows"]) == 0


def test_query_windows_closed_history_survives_alongside_open_window(session):
    """Historical closed windows must still be returned even though a
    currently-open window exists for the same (provider, account,
    window_type). Regression for a bug where ANY open window suppressed
    every closed window of that type, regardless of which window instance
    it was — since a closed window's window_end is always strictly before
    the current open window's boundary, they can never be the same
    instance and closed history should never be dropped."""
    import json

    from app.models.db import LatestUsage
    from app.services.event_query import query_windows

    now = datetime.now(UTC)
    for i in range(3):
        w_end = now - timedelta(days=7 * (i + 1))
        session.add(
            _window(
                window_start=w_end - timedelta(days=7),
                window_end=w_end,
                pct_used=80.0,
            )
        )

    card = {
        "provider_id": "anthropic",
        "account_id": "user@example.com",
        "window_type": "weekly",
        "model_id": "",
        "pct_used": 90.0,
        "unit_type": "percent",
        "reset_at": (now + timedelta(days=3)).isoformat(),
        "service_name": "Claude",
    }
    session.add(
        LatestUsage(
            provider_id="anthropic",
            account_id="user@example.com",
            window_type="weekly",
            model_id="",
            card_json=json.dumps(card),
        )
    )
    session.commit()

    result = query_windows(session, days=90)
    assert len(result["windows"]) == 4
    open_rows = [r for r in result["windows"] if r["is_open"]]
    closed_rows = [r for r in result["windows"] if not r["is_open"]]
    assert len(open_rows) == 1
    assert len(closed_rows) == 3


def test_query_windows_open_row_falls_back_to_live_usage_events(session):
    """An open window whose card has no token_usage/cost_usd (e.g. the
    percent-only Anthropic quota card) still gets tokens/cost/top_model
    filled in from a live aggregation over usage_events, instead of
    staying blank."""
    import json

    from app.models.db import LatestUsage, UsageEvent
    from app.services.event_query import query_windows

    now = datetime.now(UTC)
    reset_at = now + timedelta(days=2)

    card = {
        "provider_id": "anthropic",
        "account_id": "user@example.com",
        "window_type": "weekly",
        "model_id": "",
        "pct_used": 90.0,
        "unit_type": "percent",
        "reset_at": reset_at.isoformat(),
        "service_name": "Claude",
        # No token_usage / cost_usd — mirrors the real Anthropic card.
    }
    session.add(
        LatestUsage(
            provider_id="anthropic",
            account_id="user@example.com",
            window_type="weekly",
            model_id="",
            card_json=json.dumps(card),
        )
    )
    session.add(
        UsageEvent(
            provider_id="anthropic",
            account_id="user@example.com",
            sidecar_id="dev-01",
            event_id="e1",
            ts=now - timedelta(days=1),
            kind="message",
            model_id="sonnet",
            tokens_input=1000,
            tokens_output=500,
            cost_usd=0.05,
        )
    )
    session.commit()

    result = query_windows(session, days=30)
    open_rows = [r for r in result["windows"] if r["is_open"]]
    assert len(open_rows) == 1
    row = open_rows[0]
    assert row["pct_used"] == 90.0
    assert row["tokens_total"] == 1500
    assert row["cost_usd"] == 0.05
    assert row["top_model"] == "sonnet"


def test_query_windows_open_row_unknown_window_type_does_not_error(session):
    """An open window with a provider-specific window_type not present in
    WINDOW_DURATION (e.g. a per-model weekly quota) must not raise — it
    just keeps the card-derived (possibly None) token/cost fields."""
    import json

    from app.models.db import LatestUsage
    from app.services.event_query import query_windows

    now = datetime.now(UTC)
    reset_at = now + timedelta(days=2)

    card = {
        "provider_id": "gemini",
        "account_id": "user@example.com",
        "window_type": "weekly_opus",
        "model_id": "",
        "pct_used": 40.0,
        "unit_type": "percent",
        "reset_at": reset_at.isoformat(),
        "service_name": "Gemini",
    }
    session.add(
        LatestUsage(
            provider_id="gemini",
            account_id="user@example.com",
            window_type="weekly_opus",
            model_id="",
            card_json=json.dumps(card),
        )
    )
    session.commit()

    result = query_windows(session, days=30)
    open_rows = [r for r in result["windows"] if r["is_open"]]
    assert len(open_rows) == 1
    row = open_rows[0]
    assert row["pct_used"] == 40.0
    assert row["tokens_total"] is None
    assert row["cost_usd"] is None
    assert row["top_model"] is None


def test_query_windows_open_row_excluded_by_until(session):
    """An open window whose reset_at is >= until_dt should be excluded."""
    import json

    from app.models.db import LatestUsage
    from app.services.event_query import query_windows

    now = datetime.now(UTC)
    # Open window that started 2 days ago — should be visible without until
    reset_at_recent = now - timedelta(days=2)
    card_recent = {
        "provider_id": "anthropic",
        "account_id": "user@example.com",
        "window_type": "weekly",
        "model_id": "",
        "pct_used": 60.0,
        "reset_at": reset_at_recent.isoformat(),
    }
    session.add(
        LatestUsage(
            provider_id="anthropic",
            account_id="user@example.com",
            window_type="weekly",
            model_id="",
            card_json=json.dumps(card_recent),
        )
    )
    # Open window that started 10 days ago — should be excluded by until=5d ago
    reset_at_old = now - timedelta(days=10)
    card_old = {
        "provider_id": "openai",
        "account_id": "user@example.com",
        "window_type": "weekly",
        "model_id": "",
        "pct_used": 30.0,
        "reset_at": reset_at_old.isoformat(),
    }
    session.add(
        LatestUsage(
            provider_id="openai",
            account_id="user@example.com",
            window_type="weekly",
            model_id="",
            card_json=json.dumps(card_old),
        )
    )
    session.commit()

    # Without until: both open windows appear
    result_all = query_windows(session, days=30)
    open_all = [r for r in result_all["windows"] if r["is_open"]]
    assert len(open_all) == 2

    # With until=5 days ago: only the old window appears (recent one started after cutoff)
    until_dt = (now - timedelta(days=5)).isoformat()
    result_until = query_windows(session, days=30, until=until_dt)
    open_until = [r for r in result_until["windows"] if r["is_open"]]
    assert len(open_until) == 1
    assert open_until[0]["provider_id"] == "openai"


# ---------------------------------------------------------------------------
# Task 4: query_chart
# ---------------------------------------------------------------------------


def test_query_chart_percent_returns_fill_curves(session):
    """query_chart with metric=percent reads from quota_snapshots."""
    from app.services.event_query import query_chart

    now = datetime.now(UTC)
    for i, pct in enumerate([10.0, 25.0, 45.0]):
        session.add(
            QuotaSnapshot(
                provider_id="anthropic",
                account_id="user@example.com",
                window_type="weekly",
                model_id="",
                ts=now - timedelta(days=6 - i),
                pct_used=pct,
            )
        )
    session.commit()

    result = query_chart(session, metric="percent", days=30)
    assert "series" in result
    assert len(result["series"]) == 1
    s = result["series"][0]
    assert s["provider_id"] == "anthropic"
    assert s["window_type"] == "weekly"
    assert len(s["points"]) == 3
    assert s["points"][0]["pct_used"] == 10.0


def test_query_chart_tokens_returns_hourly_bars(session):
    """query_chart with metric=tokens uses hourly rollups for days<=7."""
    from app.models.db import UsagePeriodRollup
    from app.services.event_query import query_chart

    now = datetime.now(UTC)
    session.add(
        UsagePeriodRollup(
            provider_id="anthropic",
            account_id="user@example.com",
            period_type="hour",
            period_key=(now - timedelta(hours=2)).strftime("%Y-%m-%dT%H"),
            model_id="",
            sidecar_id="",
            tokens_input=300_000,
            tokens_output=100_000,
            cost_usd=2.50,
            msgs=15,
        )
    )
    session.commit()

    result = query_chart(session, metric="tokens", days=7)
    assert "bars" in result
    assert len(result["bars"]) >= 1
    bar = result["bars"][0]
    assert "date" in bar
    assert "ts" in bar
    total = sum(s["value"] for s in bar["segments"])
    assert total == 400_000


def test_query_chart_tokens_hourly_for_short_window(session):
    """query_chart for days=1 returns one bar per hourly rollup row (regression for 'only 2 bars' bug)."""
    from app.models.db import UsagePeriodRollup
    from app.services.event_query import query_chart

    now = datetime.now(UTC)
    for hours_ago in [1, 3, 5]:
        session.add(
            UsagePeriodRollup(
                provider_id="anthropic",
                account_id="user@example.com",
                period_type="hour",
                period_key=(now - timedelta(hours=hours_ago)).strftime("%Y-%m-%dT%H"),
                model_id="",
                sidecar_id="",
                tokens_input=10_000,
                tokens_output=5_000,
                cost_usd=0.10,
                msgs=3,
            )
        )
    session.commit()

    result = query_chart(session, metric="tokens", days=1)
    assert "bars" in result
    assert len(result["bars"]) == 3
    # Each bar must carry a full ISO timestamp
    for bar in result["bars"]:
        assert "ts" in bar
        # ts should be parseable and not just a date
        assert "T" in bar["ts"]


# ---------------------------------------------------------------------------
# Task 5: query_window_detail
# ---------------------------------------------------------------------------


def test_query_window_detail_returns_fill_and_models(session):
    """query_window_detail returns fill_series + by_model for a window."""
    from app.models.db import UsageEvent
    from app.services.event_query import query_window_detail

    now = datetime.now(UTC)
    window_start = now - timedelta(days=7)

    for i, pct in enumerate([5.0, 20.0, 40.0]):
        session.add(
            QuotaSnapshot(
                provider_id="anthropic",
                account_id="user@example.com",
                window_type="weekly",
                model_id="",
                ts=window_start + timedelta(days=i + 1),
                pct_used=pct,
            )
        )

    for model in ("sonnet", "haiku"):
        session.add(
            UsageEvent(
                provider_id="anthropic",
                account_id="user@example.com",
                event_id=model,
                model_id=model,
                ts=window_start + timedelta(days=2),
                tokens_input=10,
            )
        )
    session.commit()

    result = query_window_detail(
        session,
        provider_id="anthropic",
        account_id="user@example.com",
        window_type="weekly",
        window_start=window_start,
        window_end=now,
    )
    assert len(result["fill_series"]) == 3
    assert result["fill_series"][1]["pct_used"] == 20.0
    assert len(result["by_model"]) == 2
    model_ids = {m["model_id"] for m in result["by_model"]}
    assert "sonnet" in model_ids


# ---------------------------------------------------------------------------
# Task 6: Endpoint smoke tests
# ---------------------------------------------------------------------------


def test_windows_endpoint_returns_200(session):
    now = datetime.now(UTC)
    w = _window(
        window_start=now - timedelta(days=7),
        window_end=now,
    )
    session.add(w)
    session.commit()

    r = _client().get("/api/v1/usage/history/windows?days=30")
    assert r.status_code == 200
    data = r.json()
    assert "windows" in data
    assert data["total"] >= 1


def _closed_rows(session, *windows) -> dict:
    for w in windows:
        session.add(w)
    session.commit()
    r = _client().get("/api/v1/usage/history/windows?days=30")
    assert r.status_code == 200
    return r.json()


def _session_window(end, **kwargs) -> UsageWindow:
    return _window(
        window_type="session",
        window_start=end - timedelta(hours=5),
        window_end=end,
        **kwargs,
    )


def test_windows_endpoint_keeps_every_session_window_of_a_day(session):
    midnight = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    day = midnight - timedelta(days=2)
    data = _closed_rows(
        session,
        *[_session_window(day + timedelta(hours=h), tokens_input=h) for h in (4, 9, 14, 19)],
    )

    assert len(data["windows"]) == 4
    assert data["total"] == 4


def test_windows_endpoint_names_the_quota_pool_of_closed_rows(session):
    end = datetime.now(UTC) - timedelta(days=1)
    data = _closed_rows(
        session,
        _session_window(end, series_variant="default"),
        _session_window(end, series_variant="spark"),
        _session_window(end, series_model_id="opus", series_variant="default"),
        _session_window(end, series_model_id="opus", series_variant="spark"),
    )

    assert sorted(w["service_name"] for w in data["windows"]) == [
        "Anthropic",
        "Anthropic · opus",
        "Anthropic · opus · spark",
        "Anthropic · spark",
    ]


def test_windows_endpoint_keeps_pools_that_end_together(session):
    end = datetime.now(UTC) - timedelta(days=1)
    pools = [("gemini", "default", 95.0), ("claude", "default", 10.0)]
    data = _closed_rows(
        session,
        *[
            _session_window(end, series_model_id=m, series_variant=v, pct_used=p)
            for m, v, p in pools
        ],
    )

    assert sorted(r["pct_used"] for r in data["windows"]) == [10.0, 95.0]
    assert data["total"] == 2


def test_windows_endpoint_keeps_variants_that_end_together(session):
    end = datetime.now(UTC) - timedelta(days=1)
    data = _closed_rows(
        session,
        _session_window(end, series_variant="total"),
        _session_window(end, series_variant="code"),
    )

    assert data["total"] == 2


def test_windows_endpoint_merges_reset_jitter(session):
    # Straddles midnight: the merge must not depend on the calendar date.
    midnight = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    end = midnight - timedelta(days=1, seconds=1)
    data = _closed_rows(
        session,
        _session_window(end, tokens_input=10, pct_used=1.0),
        _session_window(end + timedelta(seconds=2), tokens_input=20, pct_used=2.0),
    )

    assert [r["pct_used"] for r in data["windows"]] == [2.0]
    assert data["total"] == 1


def test_windows_endpoint_jitter_merge_does_not_chain(session):
    """Rows 2 h apart are within half a window of their neighbour, but the
    first and last are not, so they must not all collapse into one."""
    end = datetime.now(UTC) - timedelta(days=1)
    data = _closed_rows(
        session,
        *[_session_window(end + timedelta(hours=h)) for h in (0, 2, 4)],
    )

    assert data["total"] == 2


def test_chart_endpoint_percent_returns_200(session):
    now = datetime.now(UTC)
    session.add(
        QuotaSnapshot(
            provider_id="anthropic",
            account_id="user@example.com",
            window_type="weekly",
            model_id="",
            ts=now - timedelta(days=1),
            pct_used=30.0,
        )
    )
    session.commit()

    r = _client().get("/api/v1/usage/history/chart?metric=percent&days=7")
    assert r.status_code == 200
    assert "series" in r.json()


def test_chart_endpoint_percent_stops_at_until(session):
    now = datetime.now(UTC).replace(microsecond=0)
    since = now - timedelta(days=40)
    until = now - timedelta(days=10)
    inside = until - timedelta(days=1)
    for ts in (inside, until, now - timedelta(days=1)):
        session.add(
            QuotaSnapshot(
                provider_id="anthropic",
                account_id="user@example.com",
                window_type="weekly",
                model_id="",
                ts=ts,
                pct_used=30.0,
            )
        )
    # A live card without snapshots, which would otherwise be seeded at "now".
    session.add(
        LatestUsage(
            provider_id="chatgpt",
            account_id="user@example.com",
            window_type="weekly",
            model_id="",
            card_json=json.dumps({"used_value": 50.0, "limit_value": 100.0}),
        )
    )
    session.commit()

    def fetch(**params):
        r = _client().get("/api/v1/usage/history/chart", params={"metric": "percent", **params})
        assert r.status_code == 200
        return {s["provider_id"]: s["points"] for s in r.json()["series"]}

    closed = fetch(since=since.isoformat(), until=until.isoformat())
    assert list(closed) == ["anthropic"]
    assert [parse_iso8601_utc(p["ts"]) for p in closed["anthropic"]] == [inside]

    # A range that is still running keeps the live card's point.
    running = fetch(since=since.isoformat(), until=(now + timedelta(days=1)).isoformat())
    assert len(running["chatgpt"]) == 1


def test_window_detail_endpoint_returns_200(session):
    now = datetime.now(UTC)
    w_start = now - timedelta(days=7)
    session.add(
        QuotaSnapshot(
            provider_id="anthropic",
            account_id="user@example.com",
            window_type="weekly",
            model_id="",
            ts=now - timedelta(days=3),
            pct_used=55.0,
        )
    )
    session.commit()

    r = _client().get(
        f"/api/v1/usage/history/window-detail"
        f"?provider_id=anthropic&account_id=user%40example.com"
        f"&window_type=weekly&window_start={w_start.isoformat()}&window_end={now.isoformat()}"
    )
    assert r.status_code == 200
    body = r.json()
    assert "fill_series" in body
    assert "by_model" in body


def test_window_detail_by_model_counts_only_events_inside_the_window(session):
    from app.models.db import UsageEvent
    from app.services.period_rollups import update_rollups_for_event
    from app.services.window_closer import close_window

    day = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=2)
    start, end = day + timedelta(hours=10), day + timedelta(hours=15)
    events = [
        (day + timedelta(hours=2), "sonnet", "message", 1000),
        (start - timedelta(seconds=1), "sonnet", "message", 1000),
        (start, "sonnet", "message", 50),  # start is inclusive
        (start + timedelta(hours=1), "sonnet", "message", 5),
        (start + timedelta(hours=2), "haiku", "message", 7),
        (start + timedelta(hours=3), "sonnet", "error", 999),
        (end, "sonnet", "message", 1000),  # end is exclusive
        (day + timedelta(hours=22), "sonnet", "message", 1000),
    ]
    for i, (ts, model, kind, tokens) in enumerate(events):
        event = UsageEvent(
            provider_id="anthropic",
            account_id="user@example.com",
            event_id=f"e{i}",
            ts=ts,
            model_id=model,
            kind=kind,
            tokens_input=tokens,
            tokens_output=tokens,
            cost_usd=tokens / 100,
        )
        session.add(event)
        if kind == "message":
            update_rollups_for_event(session, event)
    close_window(
        session,
        provider_id="anthropic",
        account_id="user@example.com",
        window_type="session",
        window_start=start,
        window_end=end,
    )
    session.commit()
    total = session.exec(
        select(UsageWindow).where(UsageWindow.model_id == "", UsageWindow.sidecar_id == "")
    ).one()

    r = _client().get(
        "/api/v1/usage/history/window-detail",
        params={
            "provider_id": "anthropic",
            "account_id": "user@example.com",
            "window_type": "session",
            "window_start": start.isoformat(),
            "window_end": end.isoformat(),
        },
    )

    assert r.status_code == 200
    by_model = {m["model_id"]: m for m in r.json()["by_model"]}
    assert by_model["sonnet"]["msgs"] == 2
    assert by_model["sonnet"]["tokens_total"] == 110
    assert by_model["sonnet"]["cost_usd"] == pytest.approx(0.55)
    assert by_model["haiku"]["tokens"] == 14
    assert sum(m["tokens_total"] for m in by_model.values()) == (
        total.tokens_input + total.tokens_output
    )
    assert sum(m["cost_usd"] for m in by_model.values()) == pytest.approx(total.cost_usd)


def test_window_detail_model_query_uses_the_account_time_index(session):
    from sqlalchemy import event

    from app.services.event_query import query_window_detail

    seen = []

    def _record(conn, cursor, statement, parameters, context, executemany):
        if "usage_events" in statement:
            seen.append((statement, parameters))

    now = datetime.now(UTC)
    event.listen(session.get_bind(), "before_cursor_execute", _record)
    query_window_detail(
        session,
        provider_id="anthropic",
        account_id="user@example.com",
        window_type="session",
        window_start=now - timedelta(hours=5),
        window_end=now,
    )
    event.remove(session.get_bind(), "before_cursor_execute", _record)

    [(statement, parameters)] = seen
    plan = session.connection().exec_driver_sql("EXPLAIN QUERY PLAN " + statement, parameters)
    assert "ix_usage_events_account_ts" in " ".join(row[-1] for row in plan)


def test_deltas_endpoint_rejects_malformed_since(session):
    r = _client().get("/api/v1/usage/history/deltas?since=not-a-date")
    assert r.status_code == 422
    assert "since must be" in r.json()["detail"]


def test_deltas_endpoint_rejects_malformed_until(session):
    r = _client().get("/api/v1/usage/history/deltas?until=2026-13-99")
    assert r.status_code == 422
    assert "until must be" in r.json()["detail"]


def test_windows_endpoint_rejects_malformed_since(session):
    r = _client().get("/api/v1/usage/history/windows?since=not-a-date")
    assert r.status_code == 422
    assert "since must be" in r.json()["detail"]


def test_windows_endpoint_rejects_malformed_until(session):
    r = _client().get("/api/v1/usage/history/windows?until=2026-13-99")
    assert r.status_code == 422
    assert "until must be" in r.json()["detail"]
