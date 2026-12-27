# ruff: noqa: F811 — the shared console-test `engine` fixture is imported, then requested by name
"""An account keeps every stretch the console skipped, not only the last one."""

from datetime import UTC, datetime

from sqlalchemy import text
from sqlmodel import Session, SQLModel, create_engine, select
from sqlmodel.pool import StaticPool

from app.core import db as core_db
from app.models.db import OpenCodeConsoleState, PendingUsageEvent, ProviderConfig, UsageEvent
from app.models.schemas import UsageEventPush
from app.services import opencode_console_coverage as coverage
from app.services import opencode_console_events as console
from app.services.event_ingestor import EventIngestor
from app.services.maintenance.opencode_console_overlap import replace_sidecar_window
from tests.unit.test_opencode_console_events import (  # noqa: F401 — engine is a fixture
    NOW_MS,
    FakeCollector,
    client_for,
    engine,
)

ACCOUNT = "a@example.com"
MINUTE = 60_000
DAY = 24 * 3600 * 1000


def _push(event_id, ts_ms, account_id="default"):
    return UsageEventPush(
        provider_id="opencode",
        source_app="hermes",
        account_id=account_id,
        account_source="default" if account_id == "default" else "local",
        event_id=event_id,
        ts=datetime.fromtimestamp(ts_ms / 1000, tz=UTC).isoformat(),
        model_id="m",
        tokens_input=10,
    )


def _ingest(engine, push):
    with Session(engine) as s:
        EventIngestor(s).ingest([push], sidecar_id="hermes-01")


async def _cycle(monkeypatch, at_ms, *, status=200):
    monkeypatch.setattr(console.time, "time", lambda: at_ms / 1000)
    async with client_for({None: {"items": []}}, [], status=status) as client:
        await console.collect_account(client, FakeCollector())


def _state(engine):
    with Session(engine) as s:
        return s.get(OpenCodeConsoleState, ACCOUNT)


async def test_a_second_outage_keeps_the_first_hole(engine, monkeypatch):  # noqa: F811
    t0 = NOW_MS
    with Session(engine) as s:
        s.add(ProviderConfig(provider_id="opencode", account_id=ACCOUNT))
        s.commit()
    await _cycle(monkeypatch, t0)
    await _cycle(monkeypatch, t0 + MINUTE, status=500)
    _ingest(engine, _push("held-first", t0 + 2 * MINUTE))
    await _cycle(monkeypatch, t0 + 10 * MINUTE)
    await _cycle(monkeypatch, t0 + 20 * MINUTE, status=500)
    await _cycle(monkeypatch, t0 + 30 * MINUTE)

    assert coverage.holes_of(_state(engine)) == (
        (t0 + MINUTE, t0 + 10 * MINUTE),
        (t0 + 20 * MINUTE, t0 + 30 * MINUTE),
    )
    _ingest(engine, _push("late-first", t0 + 3 * MINUTE, ACCOUNT))
    with Session(engine) as s:
        assert [p.event_id for p in s.exec(select(PendingUsageEvent))] == ["held-first"]
        assert [e.event_id for e in s.exec(select(UsageEvent))] == ["late-first"]


async def test_an_open_hole_keeps_its_start_and_old_holes_are_dropped(
    engine,  # noqa: F811
    monkeypatch,
):
    t0 = NOW_MS
    await _cycle(monkeypatch, t0)
    await _cycle(monkeypatch, t0 + MINUTE, status=500)
    await _cycle(monkeypatch, t0 + 2 * MINUTE)
    await _cycle(monkeypatch, t0 + 3 * MINUTE, status=500)
    await _cycle(monkeypatch, t0 + 40 * DAY, status=500)
    assert coverage.holes_of(_state(engine))[-1] == (t0 + 3 * MINUTE, 0)
    await _cycle(monkeypatch, t0 + 41 * DAY)
    # the first hole ended over 30 days ago; the second recovered only now
    assert coverage.holes_of(_state(engine)) == ((t0 + 3 * MINUTE, t0 + 41 * DAY),)


def test_more_holes_than_sqlite_allows_in_a_flat_filter(engine):  # noqa: F811
    holes = tuple((NOW_MS + i * 10, NOW_MS + i * 10 + 5) for i in range(5000))
    with Session(engine) as s:
        for event_id, ts in (("in-hole", NOW_MS + 49_992), ("covered", NOW_MS + 49_997)):
            s.add(
                UsageEvent(
                    provider_id="opencode",
                    account_id=ACCOUNT,
                    sidecar_id="dev-01",
                    event_id=event_id,
                    ts=datetime.fromtimestamp(ts / 1000, tz=UTC),
                    kind="message",
                    model_id="m",
                )
            )
        s.commit()
        deleted, _ = replace_sidecar_window(s, ACCOUNT, NOW_MS, NOW_MS + DAY, holes)
        assert deleted == 1
        assert [e.event_id for e in s.exec(select(UsageEvent))] == ["in-hole"]


def test_an_existing_single_hole_survives_the_migration(monkeypatch):
    old = create_engine("sqlite://", connect_args=core_db.SQLITE_CONNECT_ARGS, poolclass=StaticPool)
    SQLModel.metadata.create_all(old)
    with old.begin() as conn:
        conn.execute(text("ALTER TABLE opencode_console_state DROP COLUMN holes_json"))
        conn.execute(
            text(
                "INSERT INTO opencode_console_state (account_id, high_water_ms, covered_since_ms,"
                " hole_start_ms, hole_end_ms, backfill_from_ms, cycles, last_cycle_at,"
                " last_outcome, last_events, consecutive_failures)"
                " VALUES ('a', 0, 1, 100, 200, 0, 1, 0, 'ok', 0, 0)"
            )
        )
    monkeypatch.setattr(core_db, "engine", old)
    core_db.init_db()
    with Session(old) as s:
        state = s.get(OpenCodeConsoleState, "a")
        assert state.holes_json is None
        assert coverage.holes_of(state) == ((100, 200),)
