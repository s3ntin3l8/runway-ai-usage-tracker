"""The console request log supersedes the sidecar's copies of the same OpenCode requests."""

import pytest
from sqlmodel import Session, SQLModel, create_engine, select
from sqlmodel.pool import StaticPool

from app.core.db import SQLITE_CONNECT_ARGS, configure_sqlite_engine
from app.models.db import OpenCodeConsoleState, PendingUsageEvent, ProviderConfig, UsageEvent
from app.models.schemas import UsageEventPush
from app.services import opencode_console_coverage as coverage
from app.services.event_ingestor import EventIngestor

NOW = 1_800_000_000.0
IN_WINDOW = "2027-01-15T08:00:00+00:00"
BEFORE_WINDOW = "2020-01-01T00:00:00+00:00"


@pytest.fixture
def session():
    engine = create_engine("sqlite://", connect_args=SQLITE_CONNECT_ARGS, poolclass=StaticPool)
    configure_sqlite_engine(engine)
    SQLModel.metadata.create_all(engine)
    with Session(engine) as s:
        yield s


def account(session, account_id, *, enabled=True):
    session.add(ProviderConfig(provider_id="opencode", account_id=account_id, enabled=enabled))
    session.commit()


def state(session, account_id, *, outcome="ok", since_ms=0, cycle_at=None):
    session.add(
        OpenCodeConsoleState(
            account_id=account_id,
            covered_since_ms=since_ms,
            last_outcome=outcome,
            last_cycle_at=cycle_at if cycle_at is not None else NOW,
        )
    )
    session.commit()


def push(event_id, account_id="default", ts=IN_WINDOW, **kw):
    return UsageEventPush(
        provider_id="opencode",
        source_app="hermes",
        account_id=account_id,
        account_source="default" if account_id == "default" else "local",
        event_id=event_id,
        ts=ts,
        model_id="m",
        tokens_input=10,
        **kw,
    )


def stored(session):
    return {e.event_id for e in session.exec(select(UsageEvent)).all()}


def ingest(session, *pushes, sidecar_id="hermes-01"):
    return EventIngestor(session).ingest(list(pushes), sidecar_id=sidecar_id)


T = 1_800_000_000_000  # an arbitrary ms stamp inside any window below


class TestCoverage:
    def test_nothing_is_covered_without_a_healthy_console_account(self, session):
        account(session, "a")
        assert not coverage.console_coverage(session, now=NOW).covers("a", T, account_known=True)

    def test_an_account_is_covered_from_its_window_start(self, session):
        account(session, "a")
        state(session, "a", since_ms=T - 1000)
        cov = coverage.console_coverage(session, now=NOW)
        assert cov.covers("a", T, account_known=True)
        assert not cov.covers("a", T - 2000, account_known=True)
        assert not cov.covers("b", T, account_known=True)

    @pytest.mark.parametrize("outcome", ["session_invalid", "api_error", "no_credentials"])
    def test_a_failing_account_stops_superseding(self, session, outcome):
        account(session, "a")
        state(session, "a", outcome=outcome, since_ms=T - 1000)
        assert not coverage.console_coverage(session, now=NOW).covers("a", T, account_known=True)

    def test_a_stale_account_stops_superseding(self, session):
        account(session, "a")
        state(session, "a", since_ms=T - 1000, cycle_at=NOW - coverage.FRESH_SECONDS - 1)
        assert not coverage.console_coverage(session, now=NOW).covers("a", T, account_known=True)

    def test_an_unattributed_event_needs_every_account_covered(self, session):
        account(session, "a")
        account(session, "b")
        state(session, "a", since_ms=T - 1000)
        assert not coverage.console_coverage(session, now=NOW).covers("x", T, account_known=False)
        state(session, "b", since_ms=T - 1000)
        assert coverage.console_coverage(session, now=NOW).covers("x", T, account_known=False)

    def test_a_disabled_account_does_not_hold_coverage_back(self, session):
        account(session, "a")
        account(session, "b", enabled=False)
        state(session, "a", since_ms=T - 1000)
        assert coverage.console_coverage(session, now=NOW).covers("x", T, account_known=False)


class TestIngestPolicy:
    def _covered(self, session):
        account(session, "a@example.com")
        account(session, "b@example.com")
        for who in ("a@example.com", "b@example.com"):
            state(session, who, since_ms=int(1_700_000_000 * 1000))

    def test_sidecar_copies_are_dropped_while_every_account_is_covered(self, session, monkeypatch):
        monkeypatch.setattr(coverage.time, "time", lambda: 1_800_000_000.0)
        self._covered(session)
        result = ingest(session, push("hermes-1"), push("hermes-2", account_id="a@example.com"))
        assert stored(session) == set()
        assert result.events_duplicate == 2
        assert session.exec(select(PendingUsageEvent)).all() == []

    def test_events_before_the_window_are_kept(self, session, monkeypatch):
        monkeypatch.setattr(coverage.time, "time", lambda: 1_800_000_000.0)
        self._covered(session)
        ingest(session, push("old", account_id="a@example.com", ts=BEFORE_WINDOW))
        assert stored(session) == {"old"}

    def test_a_zen_request_is_not_in_the_go_log_and_is_kept(self, session, monkeypatch):
        monkeypatch.setattr(coverage.time, "time", lambda: 1_800_000_000.0)
        self._covered(session)
        ingest(session, push("zen", account_id="a@example.com", raw_provider_id="opencode"))
        assert stored(session) == {"zen"}

    def test_one_account_without_the_console_keeps_unattributed_events(self, session, monkeypatch):
        monkeypatch.setattr(coverage.time, "time", lambda: 1_800_000_000.0)
        account(session, "a@example.com")
        account(session, "b@example.com")
        state(session, "a@example.com", since_ms=int(1_700_000_000 * 1000))
        ingest(session, push("hermes-1"), push("known", account_id="a@example.com"))
        assert stored(session) == set()  # the covered account's own event is superseded
        assert len(session.exec(select(PendingUsageEvent)).all()) == 1

    def test_other_providers_and_the_console_itself_are_untouched(self, session, monkeypatch):
        monkeypatch.setattr(coverage.time, "time", lambda: 1_800_000_000.0)
        self._covered(session)
        other = push("m1", account_id="a@example.com").model_copy(update={"provider_id": "minimax"})
        ingest(session, other)
        ingest(
            session,
            push("opencode-console|r1", account_id="a@example.com"),
            sidecar_id=coverage.CONSOLE_SIDECAR_ID,
        )
        assert stored(session) == {"m1", "opencode-console|r1"}

    def test_a_cycle_retires_held_copies_inside_the_window(self, session, monkeypatch):
        monkeypatch.setattr(coverage.time, "time", lambda: 1_800_000_000.0)
        account(session, "a@example.com")
        account(session, "b@example.com")
        state(session, "a@example.com", since_ms=int(1_700_000_000 * 1000))
        ingest(session, push("held-in"), push("held-old", ts=BEFORE_WINDOW))
        assert len(session.exec(select(PendingUsageEvent)).all()) == 2
        state(session, "b@example.com", since_ms=int(1_700_000_000 * 1000))
        cov = coverage.console_coverage(session)
        assert coverage.retire_superseded_pending(session, cov) == 1
        session.commit()
        left = session.exec(select(PendingUsageEvent)).all()
        assert [p.event_id for p in left] == ["held-old"]


def test_retiring_held_events_spares_a_request_the_go_log_never_lists(session, monkeypatch):
    monkeypatch.setattr(coverage.time, "time", lambda: 1_800_000_000.0)
    account(session, "a@example.com")
    # Held while the console is not reading yet: one Go request and one routed to Zen.
    ingest(session, push("go"), push("zen", raw_provider_id="opencode"))
    assert {p.event_id for p in session.exec(select(PendingUsageEvent)).all()} == {"go", "zen"}
    state(session, "a@example.com", since_ms=int(1_700_000_000 * 1000))
    assert coverage.retire_superseded_pending(session, coverage.console_coverage(session)) == 1
    session.commit()
    assert {p.event_id for p in session.exec(select(PendingUsageEvent)).all()} == {"zen"}


def test_a_hole_in_the_window_is_not_covered(session):
    account(session, "a")
    session.add(
        OpenCodeConsoleState(
            account_id="a",
            covered_since_ms=T - 1000,
            hole_start_ms=T + 100,
            hole_end_ms=T + 200,
            last_outcome="ok",
            last_cycle_at=NOW,
        )
    )
    session.commit()
    cov = coverage.console_coverage(session, now=NOW)
    assert cov.covers("a", T, account_known=True)
    assert not cov.covers("a", T + 150, account_known=True)
    assert cov.covers("a", T + 300, account_known=True)
    assert not cov.covers("x", T + 150, account_known=False)


def test_a_hermes_zen_request_is_kept(session, monkeypatch):
    monkeypatch.setattr(coverage.time, "time", lambda: 1_800_000_000.0)
    account(session, "a@example.com")
    state(session, "a@example.com", since_ms=int(1_700_000_000 * 1000))
    ingest(
        session,
        push("zen", raw_provider_id="opencode-zen"),
        push("go", raw_provider_id="opencode-go"),
    )
    assert stored(session) == set()
    assert {p.event_id for p in session.exec(select(PendingUsageEvent)).all()} == {"zen"}


def test_an_event_a_tag_resolves_onto_a_covered_account_is_dropped(session, monkeypatch):
    monkeypatch.setattr(coverage.time, "time", lambda: 1_800_000_000.0)
    account(session, "a@example.com")
    account(session, "b@example.com")
    state(session, "a@example.com", since_ms=int(1_700_000_000 * 1000))
    monkeypatch.setattr(
        EventIngestor,
        "_resolve_identityless_account",
        lambda self, push, sidecar_id, parked, native: ("a@example.com", "tag"),
    )
    ingest(session, push("tagged"))
    assert stored(session) == set()


@pytest.mark.parametrize(
    ("target", "bp", "sbp", "url", "tier"),
    [
        ("opencode", "opencode-go", "", "", "opencode-go"),
        ("opencode", "opencode-zen", "", "", "opencode-zen"),
        ("opencode", "", "opencode-go", "", "opencode-go"),
        ("opencode", "auto", "", "https://opencode.ai/zen/v1/", "opencode-zen"),
        ("opencode", "auto", "", "https://opencode.ai/zen/go/v1", "opencode-go"),
        ("opencode", "opencode", "", "", None),
        ("opencode-free", "opencode-zen", "", "", None),
        ("kimi_coding", "kimi", "", "", None),
    ],
)
def test_the_hermes_tier_is_read_the_way_the_resolver_reads_the_row(target, bp, sbp, url, tier):
    from scripts.sidecar_pkg.event_extractors.hermes import opencode_tier

    assert opencode_tier(target, bp, sbp, url) == tier


def test_retiring_held_events_spares_a_hole(session, monkeypatch):
    from datetime import UTC, datetime

    monkeypatch.setattr(coverage.time, "time", lambda: 1_800_000_000.0)
    account(session, "a@example.com")
    ingest(session, push("in-hole"), push("after"))
    hole_ms = int(datetime.fromisoformat(IN_WINDOW).astimezone(UTC).timestamp() * 1000)
    session.add(
        OpenCodeConsoleState(
            account_id="a@example.com",
            covered_since_ms=int(1_700_000_000 * 1000),
            hole_start_ms=hole_ms - 10,
            hole_end_ms=hole_ms + 10,
            last_outcome="ok",
            last_cycle_at=1_800_000_000.0,
        )
    )
    session.commit()
    # both pushes share one timestamp, inside the hole: neither is retired
    assert coverage.retire_superseded_pending(session, coverage.console_coverage(session)) == 0


def test_the_hole_columns_are_added_to_existing_databases():
    from app.core.db import _DEFERRED_COLUMNS

    assert (
        "opencode_console_state",
        "hole_start_ms",
        "INTEGER NOT NULL DEFAULT 0",
    ) in _DEFERRED_COLUMNS
    assert (
        "opencode_console_state",
        "hole_end_ms",
        "INTEGER NOT NULL DEFAULT 0",
    ) in _DEFERRED_COLUMNS
