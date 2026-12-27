"""Quota pools that differ only by `variant` stay separate series (#1688)."""

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine
from sqlmodel.pool import StaticPool

from app.core.db import get_session
from app.main import app
from app.models.db import LatestUsage, QuotaSnapshot
from app.services.queries.snapshots import query_window_detail


@pytest.fixture
def session():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as s:
        yield s


@pytest.fixture
def client(session):
    app.dependency_overrides[get_session] = lambda: session
    yield TestClient(app)
    app.dependency_overrides.pop(get_session, None)


def _base() -> datetime:
    """Start of the hour before last: every chart and list bucket is in the past."""
    return datetime.now(UTC).replace(minute=0, second=0, microsecond=0) - timedelta(hours=2)


def _add(session: Session, variant: str, ts: datetime, pct: float, account: str = "a") -> None:
    session.add(
        QuotaSnapshot(
            provider_id="github",
            account_id=account,
            window_type="monthly",
            variant=variant,
            ts=ts,
            pct_used=pct,
        )
    )


def _add_two_pools(session: Session) -> datetime:
    base = _base()
    for i, (chat, premium) in enumerate([(78.0, 5.0), (79.0, 7.0), (80.0, 10.0)]):
        ts = base + timedelta(minutes=10 * i)
        _add(session, "Chat", ts, chat)
        _add(session, "Premium", ts, premium)
    session.commit()
    return base


def _chart(client, **params) -> dict[str, dict]:
    body = client.get("/api/v1/usage/history/chart", params={"days": 1, **params}).json()
    return {s["label"]: s for s in body["series"]}


def _points(series: dict) -> list[float]:
    return [p["pct_used"] for p in series["points"]]


def test_chart_draws_one_series_per_variant(session, client):
    _add_two_pools(session)

    series = _chart(client)

    assert {label: _points(s) for label, s in series.items()} == {
        "Github · Monthly · Chat": [78.0, 79.0, 80.0],
        "Github · Monthly · Premium": [5.0, 7.0, 10.0],
    }
    assert len({s["key"] for s in series.values()}) == 2


def test_chart_treats_default_and_empty_variant_as_one_unnamed_series(session, client):
    base = _base()
    _add(session, "default", base, 10.0)
    _add(session, "", base + timedelta(minutes=10), 20.0)
    session.add(
        LatestUsage(
            provider_id="github",
            account_id="a",
            window_type="monthly",
            variant="default",
            card_json='{"pct_used": 30}',
        )
    )
    session.commit()

    series = _chart(client)

    assert list(series) == ["Github · Monthly"]
    assert _points(series["Github · Monthly"]) == [10.0, 20.0]


def test_chart_keeps_accounts_apart(session, client):
    base = _base()
    _add(session, "", base, 10.0, account="a")
    _add(session, "", base + timedelta(minutes=10), 90.0, account="b")
    session.commit()

    body = client.get("/api/v1/usage/history/chart", params={"days": 1}).json()

    assert sorted((s["account_id"], _points(s)) for s in body["series"]) == [
        ("a", [10.0]),
        ("b", [90.0]),
    ]


def test_snapshot_list_returns_every_pool_with_its_own_delta(session, client):
    _add_two_pools(session)

    body = client.get("/api/v1/usage/history/snapshots", params={"days": 1}).json()

    assert body["total"] == 6
    assert [(r["variant"], r["pct_used"], r["delta"]) for r in body["rows"]] == [
        ("Chat", 80.0, 1.0),
        ("Premium", 10.0, 3.0),
        ("Chat", 79.0, 1.0),
        ("Premium", 7.0, 2.0),
        ("Chat", 78.0, None),
        ("Premium", 5.0, None),
    ]


def test_snapshot_list_treats_default_and_empty_variant_as_one_series(session, client):
    base = _base()
    _add(session, "default", base, 10.0)
    _add(session, "", base + timedelta(minutes=10), 25.0)
    session.commit()

    body = client.get("/api/v1/usage/history/snapshots", params={"days": 1}).json()

    assert [(r["variant"], r["delta"]) for r in body["rows"]] == [("", 15.0), ("", None)]


def test_window_detail_fill_series_are_separated_by_variant(session):
    base = _add_two_pools(session)

    detail = query_window_detail(
        session,
        provider_id="github",
        account_id="a",
        window_type="monthly",
        window_start=base - timedelta(days=1),
        window_end=base + timedelta(days=1),
    )

    assert [(m["variant"], m["series"][-1]["pct_used"]) for m in detail["fill_by_model"]] == [
        ("Chat", 80.0),
        ("Premium", 10.0),
    ]
    assert detail["fill_series"] == detail["fill_by_model"][0]["series"]
