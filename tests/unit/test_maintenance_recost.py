"""Tests for app/services/maintenance/recost.py."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest
from sqlalchemy import event
from sqlalchemy.exc import OperationalError
from sqlmodel import Session, SQLModel, create_engine, select
from sqlmodel.pool import StaticPool

from app.models.db import ProviderConfig, ProviderPricing, UsageEvent, UsagePeriodRollup
from app.models.schemas import UsageEventPush
from app.services.event_ingestor import EventIngestor
from app.services.maintenance import recost
from app.services.maintenance.recost import RecostChange, apply_recost, plan_recost
from app.services.maintenance.retry import LockRetryProfile
from tests.unit.lock_contention import lock_batches_after, lock_every_batch


def _session() -> Session:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    return Session(engine)


def _price(session: Session, provider_id: str, model_id: str, rate: float = 1.0) -> None:
    session.add(
        ProviderPricing(
            provider_id=provider_id,
            model_id=model_id,
            effective_from=date(2020, 1, 1),
            input_per_mtok=rate,
            output_per_mtok=rate,
            cache_read_per_mtok=0.0,
            cache_create_per_mtok=0.0,
        )
    )
    session.commit()


def _event(session: Session, **overrides) -> UsageEvent:
    base = {
        "provider_id": "chatgpt",
        "account_id": "alice@example.com",
        "sidecar_id": "dev-01",
        "event_id": f"msg_{overrides.get('event_id', 'x')}",
        "ts": datetime(2026, 9, 1, tzinfo=UTC),
        "kind": "message",
        "model_id": "gpt-6-sol",
        "tokens_input": 1_000_000,
        "tokens_output": 0,
        "cost_usd": 0.0,
    }
    base.update(overrides)
    ev = UsageEvent(**base)
    session.add(ev)
    session.commit()
    return ev


def test_plan_recost_finds_a_zero_cost_event_once_priced():
    session = _session()
    _event(session)
    _price(session, "chatgpt", "gpt-6-sol", rate=2.0)

    plan = plan_recost(session, ["chatgpt"])

    assert plan.updated == 1
    assert plan.zeroed == 0
    assert plan.affected_pairs == {("chatgpt", "alice@example.com")}
    assert len(plan.samples) == 1
    assert isinstance(plan.samples[0], RecostChange)
    assert plan.samples[0].resolved.cost_usd == 2.0  # 1M tokens @ $2/Mtok


def test_plan_recost_is_read_only():
    session = _session()
    _event(session)
    _price(session, "chatgpt", "gpt-6-sol", rate=2.0)

    plan_recost(session, ["chatgpt"])

    ev = session.exec(select(UsageEvent)).one()
    assert ev.cost_usd == 0.0  # untouched


def test_apply_recost_writes_the_new_cost_and_rebuilds_rollups():
    session = _session()
    _event(session)
    _price(session, "chatgpt", "gpt-6-sol", rate=2.0)

    result = apply_recost(session, ["chatgpt"])

    assert result.updated == 1
    ev = session.exec(select(UsageEvent)).one()
    assert ev.cost_usd == 2.0
    assert ev.cost_estimated_usd == 2.0
    lifetime = session.exec(
        select(UsagePeriodRollup).where(
            UsagePeriodRollup.period_type == "lifetime",
            UsagePeriodRollup.model_id == "",
            UsagePeriodRollup.sidecar_id == "",
        )
    ).one()
    assert lifetime.cost_usd == 2.0
    assert result.rollups_rebuilt_pairs == 1


def test_apply_recost_preloads_pricing_once_across_batch_commits():
    session = _session()
    _price(session, "chatgpt", "gpt-6-sol", rate=2.0)
    session.add_all(
        [
            UsageEvent(
                provider_id="chatgpt",
                account_id="alice@example.com",
                sidecar_id="dev-01",
                event_id=f"bulk-{i}",
                ts=datetime(2026, 9, 1, tzinfo=UTC),
                kind="message",
                model_id="gpt-6-sol",
                tokens_input=1_000_000,
                tokens_output=0,
                cost_usd=0.0,
            )
            for i in range(1001)
        ]
    )
    session.commit()
    pricing_queries: list[str] = []

    def count_pricing_query(conn, cursor, statement, parameters, context, executemany):
        if "provider_pricing" in statement.lower():
            pricing_queries.append(statement)

    bind = session.get_bind()
    event.listen(bind, "before_cursor_execute", count_pricing_query)
    try:
        result = apply_recost(session, ["chatgpt"], skip_rollups=True, skip_windows=True)
    finally:
        event.remove(bind, "before_cursor_execute", count_pricing_query)

    assert result.updated == 1001
    assert len(pricing_queries) == 1


def test_only_zero_cost_never_lowers_an_existing_cost():
    """The Data Health unpriced_models fixer's core safety contract:
    re-running recost must never lower a cost that's already nonzero,
    even if a newer/cheaper price row now resolves."""
    session = _session()
    _event(session, cost_usd=50.0)  # already has a real cost (e.g. source-reported)
    _price(session, "chatgpt", "gpt-6-sol", rate=2.0)  # would compute to $2.0 — lower

    plan = plan_recost(session, ["chatgpt"], only_zero_cost=True)

    assert plan.updated == 0
    assert plan.zeroed == 0


def test_only_zero_cost_skips_rows_still_unpriced():
    session = _session()
    _event(session)  # no price row seeded at all — stays $0.0

    plan = plan_recost(session, ["chatgpt"], only_zero_cost=True)

    assert plan.updated == 0
    assert plan.skipped_still_unpriced == 1


def test_only_zero_cost_updates_a_newly_priced_zero_cost_row():
    session = _session()
    _event(session, cost_usd=0.0)
    _price(session, "chatgpt", "gpt-6-sol", rate=2.0)

    result = apply_recost(session, ["chatgpt"], only_zero_cost=True)

    assert result.updated == 1
    ev = session.exec(select(UsageEvent)).one()
    assert ev.cost_usd == 2.0


def test_since_filters_to_events_on_or_after_the_date():
    session = _session()
    _event(session, event_id="old", ts=datetime(2026, 8, 1, tzinfo=UTC))
    _event(session, event_id="new", ts=datetime(2026, 9, 5, tzinfo=UTC))
    _price(session, "chatgpt", "gpt-6-sol", rate=2.0)

    plan = plan_recost(session, ["chatgpt"], since=date(2026, 9, 1))

    assert plan.updated == 1
    assert plan.samples[0].event_ref == "new"


def test_pay_as_you_go_billing_type_is_looked_up_from_provider_config():
    session = _session()
    session.add(
        ProviderConfig(
            provider_id="chatgpt", account_id="alice@example.com", billing_type="pay_as_you_go"
        )
    )
    session.commit()
    _event(session, cost_usd=0.0, cost_reported_usd=0.0321)
    _price(session, "chatgpt", "gpt-6-sol", rate=2.0)  # would otherwise compute $2.0

    apply_recost(session, ["chatgpt"])

    ev = session.exec(select(UsageEvent)).one()
    assert ev.cost_usd == 0.0321  # trusts the report over the estimate


def test_legacy_opencode_events_derive_reported_cost_from_cost_usd():
    """OpenCode's legacy backends logged their subscription amount straight
    into cost_usd with no cost_reported_usd populated. Recost reads that
    back as the report (cost_usd itself resolves to the same total, since
    no price row exists) and, as a one-time migration side effect, backfills
    the previously-missing cost_reported_usd column."""
    session = _session()
    _event(
        session,
        provider_id="opencode",
        model_id="some-legacy-model",
        cost_usd=0.42,
        cost_reported_usd=None,
    )
    # No price row for "some-legacy-model" at all.
    result = apply_recost(session, ["opencode"])

    assert result.updated == 1
    ev = session.exec(select(UsageEvent)).one()
    assert ev.cost_usd == 0.42  # unchanged in value...
    assert ev.cost_reported_usd == 0.42  # ...but cost_reported_usd is now backfilled

    # Idempotent: a second pass finds nothing left to change.
    second = apply_recost(session, ["opencode"])
    assert second.updated == 0
    assert second.unchanged == 1


@pytest.mark.parametrize("price_at_ingest", [None, 2.0])
def test_opencode_event_without_a_cost_follows_the_price_table(price_at_ingest):
    """#1718: neither the $0 nor the estimate stored at ingest is a report."""
    session = _session()
    session.add(
        ProviderConfig(provider_id="opencode", account_id="acct", billing_type="pay_as_you_go")
    )
    session.commit()
    if price_at_ingest is not None:
        _price(session, "opencode", "gpt-6-sol", rate=price_at_ingest)
    EventIngestor(session).ingest(
        [
            UsageEventPush(
                provider_id="opencode",
                account_id="acct",
                event_id="no-cost",
                ts="2026-09-01T00:00:00Z",
                model_id="gpt-6-sol",
                tokens_input=1_000_000,
                tokens_output=0,
            )
        ],
        sidecar_id="dev-01",
    )
    ev = session.exec(select(UsageEvent)).one()
    assert (ev.cost_usd, ev.cost_reported_usd) == (price_at_ingest or 0.0, None)

    if price_at_ingest is None:
        _price(session, "opencode", "gpt-6-sol", rate=5.0)
    else:
        session.exec(select(ProviderPricing)).one().input_per_mtok = 5.0
        session.commit()
    apply_recost(session, ["opencode"])

    session.expire_all()
    ev = session.exec(select(UsageEvent)).one()
    assert (ev.cost_usd, ev.cost_reported_usd) == (5.0, None)


def test_apply_recost_skips_error_events():
    session = _session()
    _event(session, kind="error", cost_usd=0.0)
    _price(session, "chatgpt", "gpt-6-sol", rate=2.0)

    result = apply_recost(session, ["chatgpt"])

    assert result.updated == 0
    assert result.unchanged == 0
    assert result.skipped_still_unpriced == 0


def test_apply_recost_scopes_rollup_rebuild_to_affected_pairs_only():
    session = _session()
    _event(session, provider_id="chatgpt", account_id="alice@example.com", cost_usd=0.0)
    # bob's cost already matches what the seeded rate would resolve to
    # (1M tokens @ $2/Mtok = $2.0) — genuinely unchanged, not just close.
    _event(
        session,
        event_id="2",
        provider_id="chatgpt",
        account_id="bob@example.com",
        cost_usd=2.0,
        cost_estimated_usd=2.0,
    )
    _price(session, "chatgpt", "gpt-6-sol", rate=2.0)

    result = apply_recost(session, ["chatgpt"])

    assert ("chatgpt", "bob@example.com") not in result.affected_pairs
    assert ("chatgpt", "alice@example.com") in result.affected_pairs


def test_apply_recost_skip_rollups_and_windows_flags():
    session = _session()
    _event(session)
    _price(session, "chatgpt", "gpt-6-sol", rate=2.0)

    result = apply_recost(session, ["chatgpt"], skip_rollups=True, skip_windows=True)

    assert result.rollups_rebuilt_pairs == 0
    assert result.windows_rebuilt == 0
    assert list(session.exec(select(UsagePeriodRollup))) == []


def test_recost_pages_survive_zero_filter_changes_and_ignore_new_events(monkeypatch):
    monkeypatch.setattr(recost, "_EVENT_BATCH", 3)
    s = _session()
    _price(s, "chatgpt", "gpt-6-sol", rate=2.0)
    # Equal timestamps must not skip siblings when a page boundary splits them.
    for i in range(11):
        _event(s, event_id=f"page-{i}")
    _event(s, event_id="already-priced", cost_usd=50.0)
    preview = plan_recost(s, ["chatgpt"], only_zero_cost=True, sample_size=20)
    assert preview.updated == 11
    assert [x.event_ref for x in preview.samples] == [f"page-{i}" for i in range(11)]

    def insert_during_commit(session):
        session.add(
            UsageEvent(
                provider_id="chatgpt",
                account_id="alice@example.com",
                event_id="new-during-scan",
                model_id="gpt-6-sol",
                ts=datetime(2026, 9, 2, tzinfo=UTC),
                tokens_input=1_000_000,
            )
        )

    event.listen(s, "before_commit", insert_during_commit, once=True)
    result = apply_recost(s, ["chatgpt"], only_zero_cost=True, skip_rollups=True, skip_windows=True)
    assert result.updated == 11
    costs = {r.event_id: r.cost_usd for r in s.exec(select(UsageEvent))}
    assert all(costs[f"page-{i}"] == 2.0 for i in range(11))
    assert costs["already-priced"] == 50.0
    assert costs["new-during-scan"] == 0.0


def test_recost_pages_keep_chronological_order_and_avoid_orm_payloads(monkeypatch):
    monkeypatch.setattr(recost, "_EVENT_BATCH", 2)
    s = _session()
    _price(s, "chatgpt", "gpt-6-sol", rate=2.0)
    for day in [4, 2, 5, 1, 3]:
        _event(
            s, event_id=f"day-{day}", ts=datetime(2026, 9, day, tzinfo=UTC), raw_json="x" * 10000
        )
    s.expunge_all()
    loaded = []
    event.listen(
        s,
        "loaded_as_persistent",
        lambda session, obj: loaded.append(obj) if isinstance(obj, UsageEvent) else None,
    )
    plan = plan_recost(s, ["chatgpt"])
    assert [x.event_ref for x in plan.samples] == [f"day-{day}" for day in range(1, 6)]
    assert loaded == []


def test_recost_pages_seek_the_timestamp_index_with_bound_parameters(monkeypatch):
    monkeypatch.setattr(recost, "_EVENT_BATCH", 2)
    s = _session()
    for day in range(1, 6):
        _event(s, event_id=f"seek-{day}", ts=datetime(2026, 9, day, tzinfo=UTC))
    plans = []

    def explain_pages(conn, cursor, statement, parameters, context, executemany):
        if statement.startswith("SELECT usage_events.id") and "usage_events.ts >" in statement:
            # Use actual bound operands: literal substitution can hide the OR
            # planner problem by letting SQLite see equal timestamp constants.
            with_cursor = cursor.connection.cursor()
            try:
                plans.append(
                    with_cursor.execute("EXPLAIN QUERY PLAN " + statement, parameters).fetchall()
                )
            finally:
                with_cursor.close()

    bind = s.get_bind()
    event.listen(bind, "before_cursor_execute", explain_pages)
    try:
        assert plan_recost(s, None).unchanged == 5
    finally:
        event.remove(bind, "before_cursor_execute", explain_pages)
    assert plans
    assert all(any("kind=? AND ts>?" in row[3] for row in plan) for plan in plans)


def test_recost_reprices_a_long_prompt_haiku_55_event_but_not_a_remainder():
    from app.services.pricing_seed import seed_pricing_table

    session = _session()
    seed_pricing_table(session)
    common = {
        "provider_id": "anthropic",
        "model_id": "haiku-5.5",
        "tokens_input": 150_000,
        "tokens_output": 1_000_000,
    }
    _event(session, event_id="cloud:abc:m:msg_1", **common)
    _event(session, event_id="cloud:abc:r:1:haiku-5.5", **common)

    result = apply_recost(session, ["anthropic"])

    assert result.updated == 2
    costs = {e.event_id: e.cost_usd for e in session.exec(select(UsageEvent)).all()}
    assert costs["cloud:abc:m:msg_1"] == round(0.15 * 0.50 + 2.50, 6)
    assert costs["cloud:abc:r:1:haiku-5.5"] == round(0.15 * 0.10 + 0.50, 6)


# ---------------------------------------------------------------------------
# Lock contention (#1121)
# ---------------------------------------------------------------------------


def test_apply_recost_retries_a_locked_batch_and_succeeds():
    """A transient lock on the batch write is retried, not fatal."""
    session = _session()
    _event(session)
    _price(session, "chatgpt", "gpt-6-sol", rate=2.0)
    state = lock_every_batch(session, 2)

    result = apply_recost(
        session,
        ["chatgpt"],
        lock_profile=LockRetryProfile(max_retries=6, initial_backoff=0.001),
    )

    assert state["failed"] == 2
    assert result.updated == 1
    assert session.exec(select(UsageEvent)).one().cost_usd == 2.0


def test_apply_recost_gives_up_after_the_configured_attempts():
    """A lock that never clears fails the repair — after the configured tries."""
    session = _session()
    _event(session)
    _price(session, "chatgpt", "gpt-6-sol", rate=2.0)
    state = lock_every_batch(session, 99)

    with pytest.raises(OperationalError):
        apply_recost(
            session,
            ["chatgpt"],
            lock_profile=LockRetryProfile(max_retries=3, initial_backoff=0.001),
        )

    assert state["failed"] == 3


def test_apply_recost_rebuilds_the_derived_tables_of_the_batches_it_committed(
    monkeypatch,
):
    """A run that dies half-way still leaves the rollups of the batches it did
    commit in step with the events — and the original failure still surfaces."""
    session = _session()
    _price(session, "chatgpt", "gpt-6-sol", rate=2.0)
    for index in range(5):
        _event(session, event_id=str(index))
    monkeypatch.setattr(recost, "_EVENT_BATCH", 2)
    state = lock_batches_after(session, 3)

    with pytest.raises(OperationalError):
        apply_recost(session, ["chatgpt"])

    assert state["written"] >= 3
    # The first four events were committed and re-priced; the fifth was not.
    costs = sorted(ev.cost_usd for ev in session.exec(select(UsageEvent)).all())
    assert costs == [0.0, 2.0, 2.0, 2.0, 2.0]
    # ... and the rollup of that pair was rebuilt from them.
    lifetime = session.exec(
        select(UsagePeriodRollup).where(
            UsagePeriodRollup.period_type == "lifetime",
            UsagePeriodRollup.model_id == "",
            UsagePeriodRollup.sidecar_id == "",
        )
    ).one()
    assert lifetime.cost_usd == 8.0
