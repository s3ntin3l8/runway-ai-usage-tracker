"""Merging accounts stays linear and survives concurrent writes (#1682)."""

import contextlib
import threading
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import event
from sqlmodel import Session, SQLModel, select

from app.api.endpoints import system_account_merges
from app.api.endpoints.fleet_ingest import _ingest_events
from app.core.config import settings
from app.core.db import create_sqlite_engine, get_session
from app.main import app
from app.models.db import ProviderConfig, QuotaSnapshot, UsageEvent
from app.models.schemas import UsageEventPush
from app.services import account_merge_journal
from app.services.account_merges import UnmergeRefusedError, unmerge_account
from app.services.maintenance.account_merge import merge_gauge_series
from app.services.maintenance.config_rekey import apply_rekey_config
from app.services.pricing_seed import seed_pricing_table
from tests.fixtures.test_client import TestClient

SOURCE, DESTINATION = "old@example.com", "new@example.com"
TS = datetime(2026, 5, 8, 14, tzinfo=UTC)


@pytest.fixture(name="engine")
def engine_fixture(tmp_path):
    engine = create_sqlite_engine(f"sqlite:///{tmp_path / 'merge.db'}")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        seed_pricing_table(session)
        session.commit()
    yield engine
    engine.dispose()


def _event(account_id: str, event_id: str) -> UsageEvent:
    return UsageEvent(
        provider_id="anthropic",
        account_id=account_id,
        event_id=event_id,
        ts=TS,
        model_id="sonnet",
        raw_json='{"payload": true}',
    )


def _snapshot(account_id: str, minute: int) -> QuotaSnapshot:
    return QuotaSnapshot(
        provider_id="anthropic",
        account_id=account_id,
        window_type="session",
        ts=TS + timedelta(minutes=minute),
        used_value=1.0,
        limit_value=100.0,
    )


def _ingest(engine, event_id: str, errors: list[BaseException]) -> None:
    try:
        with Session(engine) as session:
            payload = SimpleNamespace(
                events=[
                    UsageEventPush(
                        provider_id="anthropic",
                        account_id="someone@example.com",
                        event_id=event_id,
                        ts=TS.isoformat(),
                        model_id="sonnet",
                        tokens_input=10,
                        tokens_output=5,
                    )
                ],
                sidecar_id="host-1",
                sidecar_version=None,
                session_names=None,
                claude_remote_sessions=None,
            )
            _result, events_error, _n, _ne = _ingest_events(
                SimpleNamespace(session=session, payload=payload)
            )
            assert events_error is False
    except Exception as exc:  # surfaced by the test thread
        errors.append(exc)


def test_merge_survives_an_ingest_committed_while_it_reads(engine, monkeypatch):
    with Session(engine) as session:
        session.add(_event(SOURCE, "moved"))
        session.commit()

    errors: list[BaseException] = []
    ingest = threading.Thread(target=_ingest, args=(engine, "concurrent", errors))
    original = system_account_merges._account_merge_rows

    def _scan_then_ingest(*args):
        tables = original(*args)
        ingest.start()
        # Long enough for an unblocked ingest to commit; with the writer
        # reserved it is still waiting when the merge goes on.
        ingest.join(timeout=1.0)
        return tables

    monkeypatch.setattr(system_account_merges, "_account_merge_rows", _scan_then_ingest)

    with Session(engine) as session:
        app.dependency_overrides[get_session] = lambda: session
        try:
            response = TestClient(app).post(
                "/api/v1/system/provider-account-merge/apply",
                json={
                    "provider_id": "anthropic",
                    "source_account_id": SOURCE,
                    "destination_account_id": DESTINATION,
                },
                headers={"X-Admin-Key": settings.ADMIN_API_KEY or ""},
            )
        finally:
            app.dependency_overrides.clear()
    ingest.join(timeout=30)

    assert response.status_code == 200, response.text
    assert errors == []
    with Session(engine) as session:
        stored = {e.event_id: e.account_id for e in session.exec(select(UsageEvent)).all()}
    assert stored == {"moved": DESTINATION, "concurrent": "someone@example.com"}


def test_collision_work_grows_linearly(engine, monkeypatch):
    builds = 0
    original = account_merge_journal.row_identity

    def _counting(row, key):
        nonlocal builds
        builds += 1
        return original(row, key)

    monkeypatch.setattr(account_merge_journal, "row_identity", _counting)

    def _measure(provider_rows: int) -> tuple[int, int]:
        nonlocal builds
        with Session(engine) as session:
            for account_id in (SOURCE, DESTINATION):
                for row in session.exec(
                    select(QuotaSnapshot).where(QuotaSnapshot.account_id == account_id)
                ).all():
                    session.delete(row)
            session.flush()
            for minute in range(provider_rows):
                session.add(_snapshot(SOURCE, minute))
                session.add(_snapshot(DESTINATION, minute + provider_rows // 2))
            session.commit()
            builds = 0
            tables = system_account_merges._account_merge_rows(
                session, "anthropic", SOURCE, DESTINATION
            )
        collisions = sum(len(dupes) for _, _, dupes in tables)
        return builds, collisions

    small, small_collisions = _measure(50)
    large, large_collisions = _measure(200)

    assert (small_collisions, large_collisions) == (25, 100)
    # One build per destination row and one per source row for each identity.
    assert (small, large) == (100, 400)


def test_scan_skips_the_usage_event_check_and_never_reads_payloads(engine):
    with Session(engine) as session:
        session.add(_event(SOURCE, "a"))
        session.add(_event(DESTINATION, "b"))
        session.commit()

    statements: list[str] = []
    event.listen(engine, "before_cursor_execute", lambda *a: statements.append(a[2]))
    with Session(engine) as session:
        tables = system_account_merges._account_merge_rows(
            session, "anthropic", SOURCE, DESTINATION
        )

    events = next(entry for entry in tables if entry[0] is UsageEvent)
    assert (len(events[1]), events[2]) == (1, [])
    assert not any("raw_json" in statement for statement in statements)
    # The source's rows only: the destination cannot collide with them.
    assert sum("FROM usage_events" in statement for statement in statements) == 1


@pytest.mark.parametrize(
    "operation",
    [
        lambda s: unmerge_account(s, "anthropic", SOURCE),
        lambda s: merge_gauge_series(s, provider_id="anthropic", source=SOURCE, target=DESTINATION),
        lambda s: apply_rekey_config(
            s, provider_id="anthropic", old_account_id=SOURCE, new_account_id=DESTINATION
        ),
    ],
    ids=["unmerge", "merge_gauge_series", "rekey"],
)
def test_read_then_write_repairs_reserve_the_writer_first(engine, operation):
    with Session(engine) as session:
        session.add(ProviderConfig(provider_id="anthropic", account_id=SOURCE))
        session.commit()

    statements: list[str] = []
    event.listen(engine, "before_cursor_execute", lambda *a: statements.append(a[2]))
    with Session(engine) as session:
        # The unmerge has nothing to undo and refuses; only its statements matter here.
        with contextlib.suppress(UnmergeRefusedError):
            operation(session)

    assert statements[0] == "BEGIN"
    assert statements[1].startswith("UPDATE sidecar_source_revision")
    # Every transaction that reads and then writes starts the same way.
    for index, statement in enumerate(statements[:-1]):
        if statement == "BEGIN" and statements[index + 1].startswith("SELECT"):
            following = statements[index + 1 :]
            end = following.index("BEGIN") if "BEGIN" in following else len(following)
            assert not any(s.startswith(("UPDATE", "DELETE")) for s in following[:end])
