"""Tests for app/services/maintenance/windows.py — rebuilding closed
usage_windows rows after events move or get recosted.

`close_window` writes one row per grain (('',''), (model,''), ('',sidecar),
(model,sidecar), deduped), so an event with both `model_id` and `sidecar_id`
set produces 4 rows for one window identity. Assertions here check the
returned *identity* count (what the maintenance functions report) and the
all-grains row (`model_id="" and sidecar_id=""`) for the preserved
`limit_value`/`pct_used`, not the raw row count.
"""

from __future__ import annotations

import sqlite3
import tempfile
import threading
import time
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import pytest
from sqlalchemy.exc import OperationalError
from sqlmodel import Session, SQLModel, create_engine, select
from sqlmodel.pool import StaticPool

from app.core.db import configure_sqlite_engine
from app.models.db import UsageEvent, UsageWindow
from app.services.maintenance.windows import (
    _replay,
    rebuild_windows_for_providers,
    rebuild_windows_overlapping,
)
from app.services.window_closer import close_window


def _session() -> Session:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    return Session(engine)


def _event(session: Session, **overrides) -> UsageEvent:
    base = {
        "provider_id": "minimax",
        "account_id": "alice@example.com",
        "sidecar_id": "dev-01",
        "event_id": f"msg_{overrides.get('event_id', 'x')}",
        "ts": datetime(2026, 9, 1, 12, 0, tzinfo=UTC),
        "kind": "message",
        "model_id": "MiniMax-M3",
        "tokens_input": 100,
        "tokens_output": 20,
        "cost_usd": 0.05,
    }
    base.update(overrides)
    ev = UsageEvent(**base)
    session.add(ev)
    session.commit()
    return ev


def _window(session: Session, **overrides) -> UsageWindow:
    base = {
        "provider_id": "minimax",
        "account_id": "alice@example.com",
        "window_type": "weekly",
        "window_start": datetime(2026, 8, 25, tzinfo=UTC),
        "window_end": datetime(2026, 9, 1, tzinfo=UTC),
        "model_id": "",
        "sidecar_id": "",
        "msgs": 1,
        "limit_value": 100.0,
        "pct_used": 42.0,
    }
    base.update(overrides)
    w = UsageWindow(**base)
    session.add(w)
    session.commit()
    return w


def _all_grains_row(session: Session, **where) -> UsageWindow | None:
    stmt = select(UsageWindow).where(UsageWindow.model_id == "", UsageWindow.sidecar_id == "")
    for k, v in where.items():
        stmt = stmt.where(getattr(UsageWindow, k) == v)
    return session.exec(stmt).first()


def test_rebuild_windows_for_providers_preserves_limit_and_pct():
    session = _session()
    _event(session, event_id="1", ts=datetime(2026, 8, 28, tzinfo=UTC))
    _window(session)

    count = rebuild_windows_for_providers(session, ["minimax"])

    assert count == 1  # one window identity
    row = _all_grains_row(session, provider_id="minimax", account_id="alice@example.com")
    assert row is not None
    assert row.limit_value == 100.0
    assert row.pct_used == 42.0
    assert row.msgs == 1  # rebuilt from the one event, not carried over


def test_rebuild_keeps_quota_series_with_shared_window_boundaries_separate():
    session = _session()
    _event(session, event_id="1", ts=datetime(2026, 8, 28, tzinfo=UTC))
    _window(
        session,
        series_model_id="sonnet",
        series_variant="default",
        limit_value=100.0,
        pct_used=25.0,
    )
    _window(
        session, series_model_id="opus", series_variant="default", limit_value=200.0, pct_used=75.0
    )

    count = rebuild_windows_for_providers(session, ["minimax"])

    assert count == 2
    rows = list(
        session.exec(
            select(UsageWindow).where(UsageWindow.model_id == "", UsageWindow.sidecar_id == "")
        )
    )
    assert {
        (row.series_model_id, row.series_variant, row.limit_value, row.pct_used) for row in rows
    } == {
        ("sonnet", "default", 100.0, 25.0),
        ("opus", "default", 200.0, 75.0),
    }


def test_rebuild_windows_for_providers_none_means_every_provider():
    session = _session()
    _event(session, event_id="1", provider_id="minimax", ts=datetime(2026, 8, 28, tzinfo=UTC))
    _event(session, event_id="2", provider_id="kimi_coding", ts=datetime(2026, 8, 28, tzinfo=UTC))
    _window(session, provider_id="minimax")
    _window(session, provider_id="kimi_coding")

    count = rebuild_windows_for_providers(session, None)

    assert count == 2
    providers = {w.provider_id for w in session.exec(select(UsageWindow))}
    assert providers == {"minimax", "kimi_coding"}


def test_rebuild_windows_for_providers_scopes_to_the_given_providers_only():
    session = _session()
    _event(session, event_id="1", provider_id="minimax", ts=datetime(2026, 8, 28, tzinfo=UTC))
    _event(session, event_id="2", provider_id="kimi_coding", ts=datetime(2026, 8, 28, tzinfo=UTC))
    _window(session, provider_id="minimax")
    _window(session, provider_id="kimi_coding")

    rebuild_windows_for_providers(session, ["minimax"])

    kept = _all_grains_row(session, provider_id="kimi_coding")
    assert kept is not None  # untouched — out of scope
    assert kept.msgs == 1  # still the original stored row, not rebuilt (0 or otherwise)


def test_rebuild_windows_overlapping_only_touches_the_overlapping_window():
    session = _session()
    _event(session, event_id="1", ts=datetime(2026, 8, 28, tzinfo=UTC))
    overlapping = _window(session)
    overlapping_start = overlapping.window_start
    overlapping_limit = overlapping.limit_value
    _window(
        session,
        window_start=datetime(2026, 9, 1, tzinfo=UTC),
        window_end=datetime(2026, 9, 8, tzinfo=UTC),
    )

    count = rebuild_windows_overlapping(
        session,
        provider_id="minimax",
        account_ids=["alice@example.com"],
        ts_min=datetime(2026, 8, 28, tzinfo=UTC),
        ts_max=datetime(2026, 8, 28, tzinfo=UTC),
    )

    assert count == 1
    non_overlapping = _all_grains_row(session, window_start=datetime(2026, 9, 1, tzinfo=UTC))
    assert non_overlapping is not None  # untouched
    rebuilt = _all_grains_row(session, window_start=overlapping_start)
    assert rebuilt is not None
    assert rebuilt.limit_value == overlapping_limit


def test_rebuild_windows_overlapping_preserves_metadata_per_account():
    """The reassign/merge use case: events moved from `default` to a real
    account. Only accounts with a *stored* window in the overlapping range
    get their boundary rebuilt — the repair follows recorded window
    boundaries, it doesn't invent a new one for an account that never had
    one (that's a live-scrape concern, not a repair concern)."""
    session = _session()
    # Some events already moved to alice; a stray one is still under default.
    _event(
        session, event_id="1", account_id="alice@example.com", ts=datetime(2026, 8, 28, tzinfo=UTC)
    )
    _event(session, event_id="2", account_id="default", ts=datetime(2026, 8, 29, tzinfo=UTC))
    _window(session, account_id="default", limit_value=100.0, pct_used=99.0)
    _window(session, account_id="alice@example.com", limit_value=100.0, pct_used=1.0)

    count = rebuild_windows_overlapping(
        session,
        provider_id="minimax",
        account_ids=["default", "alice@example.com"],
        ts_min=datetime(2026, 8, 28, tzinfo=UTC),
        ts_max=datetime(2026, 8, 29, tzinfo=UTC),
    )

    assert count == 2  # both stored boundaries attempted
    default_row = _all_grains_row(session, provider_id="minimax", account_id="default")
    alice_row = _all_grains_row(session, provider_id="minimax", account_id="alice@example.com")
    assert default_row is not None
    assert default_row.msgs == 1  # the one event still under default
    assert alice_row is not None
    assert alice_row.msgs == 1  # the one event under alice
    # Metadata is preserved per-account, not overwritten across accounts.
    assert default_row.pct_used == 99.0
    assert alice_row.pct_used == 1.0


def test_rebuild_windows_for_providers_drops_a_window_with_no_supporting_events():
    """A window whose events all moved away entirely (nothing left in the
    range) must not survive the rebuild, even though its identity is
    still attempted (it had a stored row to seed the boundary from)."""
    session = _session()
    _window(session)  # no matching event at all

    count = rebuild_windows_for_providers(session, ["minimax"])

    assert count == 1  # attempted — it had a boundary to replay
    assert list(session.exec(select(UsageWindow))) == []  # nothing survives


def test_rebuild_windows_replays_multiple_windows_without_loss():
    """Exercise rebuild_windows_for_providers across multiple windows ensuring all survive."""
    session = _session()
    base_ts = datetime(2026, 8, 1, tzinfo=UTC)
    for i in range(5):
        ts = base_ts + timedelta(days=i * 7)
        _event(session, event_id=str(i), ts=ts)
        _window(session, window_start=ts, window_end=ts + timedelta(days=7))

    count = rebuild_windows_for_providers(session, ["minimax"])

    assert count == 5
    rows = list(
        session.exec(
            select(UsageWindow).where(UsageWindow.model_id == "", UsageWindow.sidecar_id == "")
        )
    )
    assert len(rows) == 5


def test_rebuild_windows_overlapping_retries_on_lock_contention_during_delete():
    """Simulates transient SQLite lock contention during the DELETE of rebuild_windows_overlapping."""
    session = _session()
    _event(session, event_id="1", ts=datetime(2026, 8, 28, tzinfo=UTC))
    _window(session)

    original_exec = session.exec
    attempts = 0

    def mock_exec(*args, **kwargs):
        nonlocal attempts
        stmt = args[0] if args else kwargs.get("statement")
        # Fail the delete statement on first attempt
        if hasattr(stmt, "is_delete") and stmt.is_delete:
            attempts += 1
            if attempts == 1:
                raise OperationalError("DELETE ...", {}, Exception("database is locked"))
        return original_exec(*args, **kwargs)

    with patch.object(session, "exec", side_effect=mock_exec):
        count = rebuild_windows_overlapping(
            session,
            provider_id="minimax",
            account_ids=["alice@example.com"],
            ts_min=datetime(2026, 8, 28, tzinfo=UTC),
            ts_max=datetime(2026, 8, 28, tzinfo=UTC),
            initial_backoff=0.001,
        )

    assert count == 1
    assert attempts == 2
    row = _all_grains_row(session, provider_id="minimax", account_id="alice@example.com")
    assert row is not None
    assert row.msgs == 1


def test_rebuild_windows_retries_on_lock_contention_during_replay():
    """Simulates transient SQLite lock contention during close_window replay."""
    session = _session()
    _event(session, event_id="1", ts=datetime(2026, 8, 28, tzinfo=UTC))
    _window(session)

    original_execute = session.execute
    attempts = 0

    def mock_execute(*args, **kwargs):
        nonlocal attempts
        # close_window runs a SELECT on UsageEvent before inserting UsageWindow
        attempts += 1
        if attempts == 1:
            raise OperationalError("SELECT ...", {}, Exception("database is locked"))
        return original_execute(*args, **kwargs)

    with patch.object(session, "execute", side_effect=mock_execute):
        count = rebuild_windows_overlapping(
            session,
            provider_id="minimax",
            account_ids=["alice@example.com"],
            ts_min=datetime(2026, 8, 28, tzinfo=UTC),
            ts_max=datetime(2026, 8, 28, tzinfo=UTC),
            initial_backoff=0.001,
        )

    assert count == 1
    assert attempts >= 2
    row = _all_grains_row(session, provider_id="minimax", account_id="alice@example.com")
    assert row is not None
    assert row.msgs == 1


def test_rebuild_windows_overlapping_waits_for_competing_writer():
    """Verify that rebuild_windows_overlapping honors SQLite busy_timeout against a 1s competing writer."""
    with tempfile.NamedTemporaryFile(suffix=".db") as f:
        db_path = f.name

    engine = create_engine(f"sqlite:///{db_path}", connect_args={"timeout": 30.0})
    configure_sqlite_engine(engine)
    SQLModel.metadata.create_all(engine)

    with Session(engine) as s:
        ev = UsageEvent(
            provider_id="minimax",
            account_id="alice@example.com",
            sidecar_id="dev-01",
            event_id="msg_1",
            ts=datetime(2026, 8, 28, tzinfo=UTC),
            kind="message",
            tokens_input=100,
            tokens_output=20,
            cost_usd=0.05,
        )
        s.add(ev)
        w = UsageWindow(
            provider_id="minimax",
            account_id="alice@example.com",
            window_type="weekly",
            window_start=datetime(2026, 8, 25, tzinfo=UTC),
            window_end=datetime(2026, 9, 1, tzinfo=UTC),
            model_id="",
            sidecar_id="",
            msgs=1,
        )
        s.add(w)
        s.commit()

    ready_evt = threading.Event()

    def hold_writer():
        raw_conn = sqlite3.connect(db_path, isolation_level=None)
        raw_conn.execute("BEGIN IMMEDIATE")
        ready_evt.set()
        time.sleep(1.0)
        raw_conn.execute("COMMIT")
        raw_conn.close()

    t = threading.Thread(target=hold_writer)
    t.start()
    ready_evt.wait()

    start = time.time()
    with Session(engine) as s:
        count = rebuild_windows_overlapping(
            s,
            provider_id="minimax",
            account_ids=["alice@example.com"],
            ts_min=datetime(2026, 8, 28, tzinfo=UTC),
            ts_max=datetime(2026, 8, 28, tzinfo=UTC),
        )

    duration = time.time() - start
    t.join()

    assert count == 1
    assert duration >= 0.9, f"Should have waited on busy_timeout, completed in {duration:.2f}s"


def test_replay_waits_for_competing_writer():
    """Verify that _replay honors SQLite busy_timeout against a 1.0s writer."""
    with tempfile.NamedTemporaryFile(suffix=".db") as f:
        db_path = f.name

    engine = create_engine(f"sqlite:///{db_path}", connect_args={"timeout": 30.0})
    configure_sqlite_engine(engine)
    SQLModel.metadata.create_all(engine)

    with Session(engine) as s:
        ev = UsageEvent(
            provider_id="minimax",
            account_id="alice@example.com",
            sidecar_id="dev-01",
            event_id="msg_1",
            ts=datetime(2026, 8, 28, tzinfo=UTC),
            kind="message",
            tokens_input=100,
            tokens_output=20,
            cost_usd=0.05,
        )
        s.add(ev)
        s.commit()

    index = {
        (
            "minimax",
            "alice@example.com",
            "weekly",
            datetime(2026, 8, 25, tzinfo=UTC),
            datetime(2026, 9, 1, tzinfo=UTC),
            "",
            "",
        ): (None, None)
    }

    ready_evt = threading.Event()

    def hold_writer():
        raw_conn = sqlite3.connect(db_path, isolation_level=None)
        raw_conn.execute("BEGIN IMMEDIATE")
        ready_evt.set()
        time.sleep(1.0)
        raw_conn.execute("COMMIT")
        raw_conn.close()

    t = threading.Thread(target=hold_writer)
    t.start()
    ready_evt.wait()

    start = time.time()
    with Session(engine) as s:
        _replay(s, index)

    duration = time.time() - start
    t.join()

    assert duration >= 0.9, f"Should have waited on busy_timeout, completed in {duration:.2f}s"
    with Session(engine) as s:
        rows = list(s.exec(select(UsageWindow)))
        assert len(rows) > 0


@pytest.mark.parametrize(
    "error",
    [
        RuntimeError("interrupted"),
        KeyboardInterrupt(),
        OperationalError("INSERT ...", {}, Exception("database is locked")),
    ],
    ids=["crash", "interrupt", "lock-exhausted"],
)
def test_interrupted_rebuild_loses_no_window_and_a_rerun_completes(tmp_path, error):
    engine = create_engine(f"sqlite:///{tmp_path / 'windows.db'}")
    configure_sqlite_engine(engine)
    SQLModel.metadata.create_all(engine)
    base_ts = datetime(2026, 8, 1, tzinfo=UTC)
    with Session(engine) as session:
        for i in range(5):
            ts = base_ts + timedelta(days=i * 7)
            _event(session, event_id=str(i), ts=ts)
            _window(
                session,
                window_start=ts,
                window_end=ts + timedelta(days=7),
                limit_value=100.0 + i,
                pct_used=10.0 + i,
            )

    calls = 0

    def failing_close_window(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 3:
            raise error
        return close_window(*args, **kwargs)

    def stored(session: Session) -> list[tuple[float | None, float | None]]:
        rows = session.exec(
            select(UsageWindow)
            .where(UsageWindow.model_id == "", UsageWindow.sidecar_id == "")
            .order_by(UsageWindow.window_end)
        )
        return [(w.limit_value, w.pct_used) for w in rows]

    expected = [(100.0 + i, 10.0 + i) for i in range(5)]
    with Session(engine) as session:
        with (
            patch("app.services.maintenance.windows.close_window", failing_close_window),
            pytest.raises(type(error)),
        ):
            rebuild_windows_for_providers(session, ["minimax"], max_retries=1)
        # A caller committing after the failure must not commit a pending delete.
        session.commit()
        assert stored(session) == expected

    with Session(engine) as session:
        assert rebuild_windows_for_providers(session, ["minimax"]) == 5
        assert stored(session) == expected
