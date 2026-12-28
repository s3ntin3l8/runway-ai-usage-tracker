"""Running a reassign or legacy retag again after an interrupted run."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from sqlmodel import Session, SQLModel, create_engine, select
from sqlmodel.pool import StaticPool

from app.models.db import UsageEvent, UsagePeriodRollup, UsageWindow
from app.services.maintenance import rebuild
from app.services.maintenance.event_reassign import apply_reassign_default
from app.services.maintenance.legacy_retag import apply_legacy_retag
from app.services.maintenance.windows import rebuild_stale_windows
from app.services.period_rollups import rebuild_rollups_for_pairs, rollups_match_events
from app.services.window_closer import close_window, window_totals

_DAYS = (1, 2)


def _session() -> Session:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    return Session(engine)


def _event(session: Session, event_id: str, provider_id: str, account_id: str, **kw) -> None:
    fields = {
        "sidecar_id": "dev-01",
        "ts": datetime(2026, 9, 1, 12, tzinfo=UTC),
        "kind": "message",
        "model_id": "m",
        "tokens_input": 100,
        "cost_usd": 0.05,
    } | kw
    session.add(
        UsageEvent(event_id=event_id, provider_id=provider_id, account_id=account_id, **fields)
    )
    session.commit()


def _seed_derived(session: Session, *pairs: tuple[str, str]) -> None:
    rebuild_rollups_for_pairs(session, set(pairs))
    for provider_id, account_id in pairs:
        for day in _DAYS:
            close_window(
                session,
                provider_id=provider_id,
                account_id=account_id,
                window_type="daily",
                window_start=datetime(2026, 9, day, tzinfo=UTC),
                window_end=datetime(2026, 9, day + 1, tzinfo=UTC),
                limit_value=10.0,
            )
    session.commit()


def _interrupt(monkeypatch: pytest.MonkeyPatch, apply) -> None:
    """Run `apply` with every rollup rebuild failing, after its event writes."""

    def _boom(*_args, **_kwargs):
        raise RuntimeError("database is locked")

    with monkeypatch.context() as patch:
        patch.setattr(rebuild, "rebuild_rollups_for_pairs", _boom)
        with pytest.raises(RuntimeError, match="database is locked"):
            apply()


def _assert_matches_events(session: Session, *pairs: tuple[str, str]) -> None:
    for pair in pairs:
        assert rollups_match_events(session, *pair), pair
    identities: dict[tuple, dict[tuple[str, str], UsageWindow]] = {}
    for w in session.exec(select(UsageWindow)):
        key = (w.provider_id, w.account_id, w.window_start, w.window_end)
        identities.setdefault(key, {})[(w.model_id, w.sidecar_id)] = w
    for (provider_id, account_id, start, end), stored in identities.items():
        expected = window_totals(
            session,
            provider_id=provider_id,
            account_id=account_id,
            window_start=start,
            window_end=end,
        )
        assert stored.keys() == expected.keys(), (provider_id, account_id, start)
        for grain, totals in expected.items():
            actual = {name: getattr(stored[grain], name) for name in totals}
            # Costs are float sums; counts and tokens must be exact.
            assert actual == totals | {"cost_usd": pytest.approx(totals["cost_usd"])}, grain


def _snapshot(session: Session) -> list:
    session.expire_all()
    return [
        sorted(
            (row.model_dump() for row in session.exec(select(model))),
            key=lambda d: d["id"],
        )
        for model in (UsageEvent, UsagePeriodRollup, UsageWindow)
    ]


_A, _B = ("minimax", "default"), ("minimax", "alice")


def _reassign_fixture() -> Session:
    session = _session()
    _event(session, "1", *_A)
    _event(session, "2", *_A, ts=datetime(2026, 9, 2, 12, tzinfo=UTC))
    _event(session, "3", *_B)
    _event(session, "4", *_B, ts=datetime(2026, 9, 2, 12, tzinfo=UTC))
    _seed_derived(session, _A, _B)
    return session


@pytest.mark.parametrize("event_ids", [None, ["1", "2"]])
def test_reassign_rerun_completes_an_interrupted_run(monkeypatch, event_ids):
    session = _reassign_fixture()

    def _apply():
        return apply_reassign_default(
            session, provider_id="minimax", source="default", target="alice", event_ids=event_ids
        )

    _interrupt(monkeypatch, _apply)
    assert not rollups_match_events(session, *_B)  # the run really left them stale

    result = _apply()

    assert result.moved == 0
    assert result.rollups_rebuilt_pairs == 2
    assert result.windows_rebuilt == 4
    _assert_matches_events(session, _A, _B)
    assert all(w.limit_value == 10.0 for w in session.exec(select(UsageWindow)))

    before = _snapshot(session)
    again = _apply()
    assert (again.moved, again.rollups_rebuilt_pairs, again.windows_rebuilt) == (0, 0, 0)
    assert _snapshot(session) == before


def test_reassign_rerun_rebuilds_windows_outside_the_remaining_events(monkeypatch):
    session = _reassign_fixture()
    _interrupt(
        monkeypatch,
        lambda: apply_reassign_default(
            session, provider_id="minimax", source="default", target="alice", event_ids=["1"]
        ),
    )

    # Only the day-2 event is left to move; day 1 must still be repaired.
    result = apply_reassign_default(
        session, provider_id="minimax", source="default", target="alice"
    )

    assert result.moved == 1
    _assert_matches_events(session, _A, _B)


def test_legacy_retag_rerun_completes_an_interrupted_run(monkeypatch):
    session = _session()
    home, work, solo = ("opencode-xai", "home"), ("xai", "work"), ("xai", "solo")
    # xai/work loses one of two events, xai/solo its only one.
    _event(session, "1", *home, tokens_input=500)
    _event(session, "1", *work)
    _event(session, "2", *work)
    _event(session, "3", *home)
    _event(session, "4", *solo)
    _event(session, "4", *home, tokens_input=500)
    _seed_derived(session, home, work, solo)

    _interrupt(monkeypatch, lambda: apply_legacy_retag(session, "opencode-xai"))

    apply_legacy_retag(session, "opencode-xai")

    _assert_matches_events(session, home, ("xai", "home"), work, solo)

    before = _snapshot(session)
    again = apply_legacy_retag(session, "opencode-xai")
    assert (again.rollups_rebuilt_pairs, again.windows_rebuilt) == (0, 0)
    assert _snapshot(session) == before


def test_one_token_of_drift_is_stale_at_large_totals():
    session = _session()
    _event(session, "1", *_A, tokens_input=2_000_000_000)
    _seed_derived(session, _A)
    assert rollups_match_events(session, *_A)
    assert rebuild_stale_windows(session, providers=["minimax"]) == 0

    event = session.exec(select(UsageEvent)).one()
    event.tokens_input += 1
    session.add(event)
    session.commit()

    assert not rollups_match_events(session, *_A)
    assert rebuild_stale_windows(session, providers=["minimax"]) == 1
