"""The Grok cloud ledger supersedes the sidecar's unified-login copies of the same requests."""

import pytest
from sqlmodel import Session, SQLModel, create_engine, select
from sqlmodel.pool import StaticPool

from app.core.db import SQLITE_CONNECT_ARGS, configure_sqlite_engine
from app.models.db import PendingUsageEvent, ProviderConfig, UsageEvent, XaiCloudState
from app.models.schemas import UsageEventPush
from app.services import xai_cloud_coverage as coverage
from app.services.event_ingestor import EventIngestor

NOW = 1_800_000_000.0
IN_WINDOW = "2027-01-15T08:00:00+00:00"
BEFORE_WINDOW = "2020-01-01T00:00:00+00:00"
T = 1_800_000_000_000


@pytest.fixture
def session():
    engine = create_engine("sqlite://", connect_args=SQLITE_CONNECT_ARGS, poolclass=StaticPool)
    configure_sqlite_engine(engine)
    SQLModel.metadata.create_all(engine)
    with Session(engine) as s:
        yield s


def state(session, account_id, *, outcome="ok", since_ms=T - 1000, cycle_at=None, holes=None):
    session.add(
        XaiCloudState(
            account_id=account_id,
            covered_since_ms=since_ms,
            last_outcome=outcome,
            last_cycle_at=cycle_at if cycle_at is not None else NOW,
            holes_json=holes,
        )
    )
    session.commit()


def push(
    event_id,
    *,
    account_id="a@example.com",
    ts=IN_WINDOW,
    source_app="xai_cli",
    credential_origin="file:/home/a/.grok/auth.json#abc123",
    **kw,
):
    return UsageEventPush(
        provider_id="xai",
        source_app=source_app,
        account_id=account_id,
        account_source="local" if account_id != "default" else "default",
        credential_origin=credential_origin,
        event_id=event_id,
        ts=ts,
        model_id="grok-4.7",
        tokens_input=10,
        **kw,
    )


def stored(session):
    return {e.event_id for e in session.exec(select(UsageEvent)).all()}


def ingest(session, *pushes, sidecar_id="laptop"):
    return EventIngestor(session).ingest(list(pushes), sidecar_id=sidecar_id)


class TestCoverage:
    def test_nothing_is_covered_without_a_healthy_cloud_account(self, session):
        assert not coverage.cloud_coverage(session, now=NOW).covers(
            "a@example.com", T, account_known=True
        )

    def test_an_account_is_covered_from_its_window_start(self, session):
        state(session, "a@example.com")
        cov = coverage.cloud_coverage(session, now=NOW)
        assert cov.covers("a@example.com", T, account_known=True)
        assert not cov.covers("a@example.com", T - 2000, account_known=True)
        assert not cov.covers("b@example.com", T, account_known=True)
        assert not cov.covers("a@example.com", T, account_known=False)

    @pytest.mark.parametrize("outcome", ["session_invalid", "api_error", "no_credentials"])
    def test_a_failing_account_stops_superseding(self, session, outcome):
        state(session, "a@example.com", outcome=outcome)
        assert not coverage.cloud_coverage(session, now=NOW).covers(
            "a@example.com", T, account_known=True
        )

    def test_a_stale_account_stops_superseding(self, session):
        state(session, "a@example.com", cycle_at=NOW - coverage.FRESH_SECONDS - 1)
        assert not coverage.cloud_coverage(session, now=NOW).covers(
            "a@example.com", T, account_known=True
        )

    def test_a_hole_in_the_window_is_not_covered(self, session):
        state(session, "a@example.com", holes=f"[[{T + 100}, {T + 200}]]")
        cov = coverage.cloud_coverage(session, now=NOW)
        assert cov.covers("a@example.com", T, account_known=True)
        assert not cov.covers("a@example.com", T + 150, account_known=True)
        assert cov.covers("a@example.com", T + 300, account_known=True)

    def test_an_open_hole_covers_everything_after_its_start(self, session):
        state(session, "a@example.com", holes=f"[[{T + 100}, 0]]")
        cov = coverage.cloud_coverage(session, now=NOW)
        assert cov.covers("a@example.com", T, account_known=True)
        assert not cov.covers("a@example.com", T + 150, account_known=True)

    def test_unreadable_holes_fail_closed_to_no_holes(self, session):
        state(session, "a@example.com", holes="not-json")
        assert coverage.holes_of(session.get(XaiCloudState, "a@example.com")) == ()


class TestIngestPolicy:
    def test_unified_sidecar_copy_is_dropped_while_the_account_is_covered(
        self, session, monkeypatch
    ):
        monkeypatch.setattr(coverage.time, "time", lambda: NOW)
        state(session, "a@example.com")
        result = ingest(session, push("local-1"))
        assert stored(session) == set()
        assert result.events_duplicate == 1

    def test_direct_login_and_other_clients_are_kept(self, session, monkeypatch):
        monkeypatch.setattr(coverage.time, "time", lambda: NOW)
        state(session, "a@example.com")
        ingest(
            session,
            push("direct", credential_origin="path:/home/a/.grok/auth.json#abc123"),
            push("other-app", source_app="opencode"),
            push("other-provider").model_copy(update={"provider_id": "minimax"}),
        )
        assert stored(session) == {"direct", "other-app", "other-provider"}

    def test_events_before_the_window_are_kept(self, session, monkeypatch):
        monkeypatch.setattr(coverage.time, "time", lambda: NOW)
        state(session, "a@example.com")
        ingest(session, push("old", ts=BEFORE_WINDOW))
        assert stored(session) == {"old"}

    def test_a_hole_keeps_the_sidecar_copy(self, session, monkeypatch):
        monkeypatch.setattr(coverage.time, "time", lambda: NOW)
        state(session, "a@example.com", holes=f"[[{T - 1}, {T + 1}]]")
        ingest(session, push("in-hole"))
        assert stored(session) == {"in-hole"}

    def test_the_clouds_own_events_are_untouched(self, session, monkeypatch):
        monkeypatch.setattr(coverage.time, "time", lambda: NOW)
        state(session, "a@example.com")
        ingest(
            session,
            push("xai-cloud|item_1", credential_origin=None),
            sidecar_id=coverage.CLOUD_SIDECAR_ID,
        )
        assert stored(session) == {"xai-cloud|item_1"}

    def test_an_unresolved_unified_event_is_held_not_dropped(self, session, monkeypatch):
        monkeypatch.setattr(coverage.time, "time", lambda: NOW)
        state(session, "a@example.com")
        ingest(session, push("unresolved", account_id="default"))
        assert stored(session) == set()
        assert [p.event_id for p in session.exec(select(PendingUsageEvent)).all()] == ["unresolved"]

    def test_a_failing_account_keeps_the_sidecar_copy(self, session, monkeypatch):
        monkeypatch.setattr(coverage.time, "time", lambda: NOW)
        state(session, "a@example.com", outcome="api_error")
        ingest(session, push("local-1"))
        assert stored(session) == {"local-1"}


class TestPendingRetirement:
    def test_retire_drops_held_unified_copies_inside_the_window(self, session, monkeypatch):
        monkeypatch.setattr(coverage.time, "time", lambda: NOW)
        state(session, "a@example.com")
        ingest(
            session,
            push("held", account_id="default"),
            push("held-old", account_id="default", ts=BEFORE_WINDOW),
            push(
                "held-direct",
                account_id="default",
                credential_origin="path:/home/a/.grok/auth.json#abc123",
            ),
        )
        assert len(session.exec(select(PendingUsageEvent)).all()) == 3
        cov = coverage.cloud_coverage(session, now=NOW)
        assert coverage.retire_superseded_pending(session, cov) == 1
        session.commit()
        left = {p.event_id for p in session.exec(select(PendingUsageEvent)).all()}
        assert left == {"held-old", "held-direct"}

    def test_retire_waits_for_every_known_account(self, session, monkeypatch):
        monkeypatch.setattr(coverage.time, "time", lambda: NOW)
        for account_id in ("a@example.com", "b@example.com"):
            session.add(ProviderConfig(provider_id="xai", account_id=account_id))
        session.commit()
        state(session, "a@example.com")
        ingest(session, push("held", account_id="default"))
        cov = coverage.cloud_coverage(session, now=NOW)
        assert not cov.all_covered
        assert coverage.retire_superseded_pending(session, cov) == 0

    def test_retire_spares_a_held_copy_in_a_hole(self, session, monkeypatch):
        monkeypatch.setattr(coverage.time, "time", lambda: NOW)
        state(session, "a@example.com", holes=f"[[{T - 10}, {T + 10}]]")
        ingest(session, push("in-hole", account_id="default"))
        cov = coverage.cloud_coverage(session, now=NOW)
        assert coverage.retire_superseded_pending(session, cov) == 0


def test_pending_gaps_column_is_added_to_existing_databases():
    from app.core.db import _DEFERRED_COLUMNS

    assert ("xai_cloud_state", "pending_gaps_json", "TEXT") in _DEFERRED_COLUMNS
