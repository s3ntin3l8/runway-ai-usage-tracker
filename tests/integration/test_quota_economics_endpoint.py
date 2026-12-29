"""`GET /api/v1/usage/quota-economics`: tokens one percent of a quota buys."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlmodel import Session, SQLModel, create_engine, select
from sqlmodel.pool import StaticPool

from app.core.cache import cache_clear
from app.core.db import get_session
from app.main import app
from app.models.db import UsageWindow
from tests.fixtures.test_client import TestClient

NOW = datetime.now(UTC).replace(microsecond=0)
URL = "/api/v1/usage/quota-economics?days=90"


@pytest.fixture
def session():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as s:
        app.dependency_overrides[get_session] = lambda: s
        cache_clear()
        yield s
        cache_clear()
        app.dependency_overrides.pop(get_session, None)


def _windows(
    session: Session,
    rates: list[int],
    *,
    pcts: list[float] | None = None,
    window_type: str = "weekly",
    provider_id: str = "anthropic",
    series_model_id: str = "",
    series_variant: str = "default",
    model_id: str = "",
    sidecar_id: str = "",
) -> None:
    """One closed window per rate, oldest first, a day apart and ending yesterday."""
    pcts = pcts or [50.0] * len(rates)
    length = timedelta(hours=5 if window_type == "session" else 24)
    for i, (rate, pct) in enumerate(zip(rates, pcts, strict=True)):
        end = NOW - timedelta(days=len(rates) - i)
        total = int(rate * pct)
        session.add(
            UsageWindow(
                provider_id=provider_id,
                account_id="acc-1",
                window_type=window_type,
                window_start=end - length,
                window_end=end,
                series_model_id=series_model_id,
                series_variant=series_variant,
                model_id=model_id,
                sidecar_id=sidecar_id,
                # A tenth outside the cache, spread over all five components.
                tokens_input=total // 20,
                tokens_output=total // 40,
                tokens_reasoning=total // 40,
                tokens_cache_read=total * 7 // 10,
                tokens_cache_create=total * 2 // 10,
                pct_used=pct,
            )
        )
    session.commit()


def _series(url: str = URL) -> list[dict]:
    cache_clear()
    response = TestClient(app).get(url)
    assert response.status_code == 200, response.text
    return response.json()["series"]


def test_stable_series(session):
    _windows(session, [1000, 1000, 1000, 1000])

    [series] = _series()

    assert series["windows"] == 4
    assert series["coarse"] is False
    assert series["with_cache"] == {
        "tokens_per_pct": 1000,
        "full_window_tokens": 100_000,
        "change_pct": 0,
        "session_pct_of_week": None,
    }
    assert series["without_cache"]["tokens_per_pct"] == 100
    point = series["points"][0]
    assert (point["pct_used"], point["tokens"], point["tokens_no_cache"]) == (50, 50_000, 5000)
    ends = [p["window_end"] for p in series["points"]]
    assert ends == sorted(ends)


def test_drop_in_the_rate(session):
    _windows(session, [1000, 1000, 1000, 600, 600])

    [series] = _series()

    # Newest two against the earlier three.
    assert series["with_cache"]["change_pct"] == pytest.approx(-40)
    assert series["with_cache"]["tokens_per_pct"] == 1000


def test_series_below_the_minimum_has_no_rate(session):
    _windows(session, [1000, 1000])

    [series] = _series()

    assert series["windows"] == 2
    assert len(series["points"]) == 2
    assert set(series["with_cache"].values()) == {None}
    assert set(series["without_cache"].values()) == {None}


def test_windows_under_five_percent_and_without_tokens_are_ignored(session):
    _windows(session, [9000, 1000, 0, 1000, 1000], pcts=[4.9, 5.0, 50.0, 50.0, 50.0])

    [series] = _series()

    assert series["windows"] == 3
    assert series["with_cache"]["tokens_per_pct"] == 1000


def test_coarse_series_is_flagged(session):
    _windows(session, [1000] * 5, pcts=[20.0, 20.0, 40.0, 40.0, 60.0])

    assert _series()[0]["coarse"] is True


def test_per_model_series_is_kept_apart_from_the_aggregate(session):
    _windows(session, [1000, 1000, 1000])
    _windows(session, [900, 900, 900], series_model_id="sonnet")
    _windows(session, [400, 400, 400], series_model_id="sonnet", model_id="sonnet-4.6")

    aggregate, sonnet = _series()

    assert (aggregate["series_model_id"], sonnet["series_model_id"]) == ("", "sonnet")
    assert aggregate["with_cache"]["tokens_per_pct"] == 1000
    assert sonnet["with_cache"]["tokens_per_pct"] == 400


def test_per_model_series_counts_only_its_models(session):
    # The total row also holds the Opus tokens; only Sonnet's spend this quota.
    _windows(session, [1000, 1000, 1000], series_model_id="sonnet")
    _windows(session, [300, 300, 300], series_model_id="sonnet", model_id="sonnet-4.6")
    _windows(session, [600, 600, 600], series_model_id="sonnet", model_id="opus-4.8")
    _windows(session, [100, 100, 100], series_model_id="sonnet", model_id="sonnet-5")
    # A host's share of a model is already in that model's all-host row.
    _windows(
        session,
        [200, 200, 200],
        series_model_id="sonnet",
        model_id="sonnet-4.6",
        sidecar_id="host-a",
    )

    [series] = _series()

    assert series["with_cache"]["tokens_per_pct"] == 400
    assert series["without_cache"]["tokens_per_pct"] == 40
    assert series["points"][0]["tokens"] == 20_000


@pytest.mark.parametrize("series_model_id", ["fable", "oauth_apps"])
def test_per_model_series_matching_no_breakdown_row_has_no_rate(session, series_model_id):
    _windows(session, [1000, 1000, 1000], series_model_id=series_model_id)
    _windows(session, [600, 600, 600], series_model_id=series_model_id, model_id="opus-4.8")

    assert _series() == []


def test_unclassified_gemini_series_counts_its_own_model(session):
    series = {"provider_id": "gemini", "series_model_id": "gemini-4-argon"}
    _windows(session, [1000, 1000, 1000], **series)
    _windows(session, [300, 300, 300], **series, model_id="gemini-4-argon")
    _windows(session, [600, 600, 600], **series, model_id="pro-3.1-preview")

    [argon] = _series()

    assert argon["with_cache"]["tokens_per_pct"] == 300


def test_breakdown_rows_do_not_change_the_aggregate(session):
    _windows(session, [1000, 1000, 1000])
    before = _series()

    _windows(session, [1, 1, 1], model_id="opus")
    _windows(session, [2, 2, 2], sidecar_id="host-a")
    _windows(session, [3, 3, 3], model_id="opus", sidecar_id="host-a")

    assert _series() == before


def test_rows_without_a_series_identity_are_left_out(session):
    _windows(session, [1000, 1000, 1000], series_variant="")

    assert _series() == []


def test_reset_jitter_counts_one_window(session):
    _windows(session, [1000, 1000, 1000])
    row = session.exec(select(UsageWindow)).first()
    assert row is not None
    end = row.window_end + timedelta(seconds=2)
    session.add(
        UsageWindow(
            provider_id=row.provider_id,
            account_id=row.account_id,
            window_type=row.window_type,
            window_start=row.window_start,
            window_end=end,
            series_variant=row.series_variant,
            tokens_input=1,
            pct_used=row.pct_used,
        )
    )
    session.commit()

    assert _series()[0]["windows"] == 3


def test_range_selects_windows_by_their_end(session):
    _windows(session, [1000, 1000, 1000, 1000])
    since = (NOW - timedelta(days=3, hours=1)).isoformat().replace("+00:00", "Z")
    until = (NOW - timedelta(days=1, hours=1)).isoformat().replace("+00:00", "Z")

    [series] = _series(f"/api/v1/usage/quota-economics?since={since}&until={until}")

    assert series["windows"] == 2


def test_one_session_as_a_share_of_the_week(session):
    _windows(session, [8000, 8000, 8000])
    _windows(session, [1000, 1000, 1000], window_type="session")

    by_type = {s["window_type"]: s for s in _series()}

    # A full session is 100k tokens, which is 12.5 weekly percent.
    assert by_type["session"]["with_cache"]["session_pct_of_week"] == pytest.approx(12.5)
    assert by_type["session"]["without_cache"]["session_pct_of_week"] == pytest.approx(12.5)
    assert by_type["weekly"]["with_cache"]["session_pct_of_week"] is None


def test_invalid_since_is_rejected(session):
    assert TestClient(app).get("/api/v1/usage/quota-economics?since=nope").status_code == 422
