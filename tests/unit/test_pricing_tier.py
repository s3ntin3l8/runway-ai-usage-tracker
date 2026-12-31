"""Service-tier pricing (fast mode, batch): calculator, SQL twin, seeds, migration, recost."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from sqlalchemy import select as sa_select
from sqlalchemy import text
from sqlmodel import Session, SQLModel, create_engine, select
from sqlmodel.pool import StaticPool

from app.core.db import _add_columns_if_missing
from app.models.db import ProviderPricing, UsageEvent
from app.services.cost_calculator import compute_event_cost_breakdown
from app.services.maintenance.event_cost import resolve_event_cost
from app.services.maintenance.recost import apply_recost, plan_recost
from app.services.maintenance.sql_cost import sql_cost
from app.services.pricing_seed import _TIER_MULTIPLIERS, PRICING_SEED, seed_pricing_table
from app.services.pricing_tier import missing_tier, requested_tier, tier_multiplier

TS = datetime(2026, 12, 15, 12, tzinfo=UTC)


@pytest.fixture
def session():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as s:
        seed_pricing_table(s)
        yield s


def _cost(session, provider, model, *, speed=None, tier=None, tokens_input=100_000, out=100_000):
    """Cost of an event scaled to a per-million basis (x10 for the default 100k tokens
    each way), so the expectations read as list prices while the prompt stays under
    the 272K long-context threshold."""
    scale = 10 if (tokens_input, out) == (100_000, 100_000) else 1
    return (
        scale
        * compute_event_cost_breakdown(
            session,
            provider_id=provider,
            model_id=model,
            ts=TS,
            tokens_input=tokens_input,
            tokens_output=out,
            tokens_cache_read=0,
            tokens_cache_create=0,
            speed=speed,
            service_tier=tier,
        ).total
    )


def test_requested_tier_keys_on_speed_not_on_priority():
    assert requested_tier("fast", "priority") == "fast"
    assert requested_tier("fast", None) == "fast"
    assert requested_tier("standard", "batch") == "batch"
    # Anthropic's Priority Tier commitment is not a priced tier.
    assert requested_tier("standard", "priority") is None
    assert requested_tier(None, None) is None
    assert requested_tier("fast", "batch") == "fast"


def test_gpt_6_3_astra_fast_and_batch(session):
    assert _cost(session, "chatgpt", "gpt-6.3-astra") == pytest.approx(8 + 40)
    assert _cost(session, "chatgpt", "gpt-6.3-astra", speed="fast", tier="priority") == (
        pytest.approx(16 + 80)
    )
    assert _cost(session, "chatgpt", "gpt-6.3-astra", tier="batch") == pytest.approx(4 + 20)


def test_fast_follows_the_long_context_tier(session):
    # >272K input bills the whole event at the long rates ($16 in); fast doubles it.
    std = _cost(session, "chatgpt", "gpt-6.3-astra", tokens_input=272_001, out=0)
    fast = _cost(session, "chatgpt", "gpt-6.3-astra", speed="fast", tokens_input=272_001, out=0)
    assert std == pytest.approx(272_001 / 1e6 * 16)
    assert fast == pytest.approx(272_001 / 1e6 * 32)
    at_threshold = _cost(
        session, "chatgpt", "gpt-6.3-astra", speed="fast", tokens_input=272_000, out=0
    )
    assert at_threshold == pytest.approx(272_000 / 1e6 * 16)


def test_batch_follows_the_long_context_tier(session):
    # >272K input bills at the long rate ($16 in); batch halves it, at and above the boundary.
    over = _cost(session, "chatgpt", "gpt-6.3-astra", tier="batch", tokens_input=272_001, out=0)
    at = _cost(session, "chatgpt", "gpt-6.3-astra", tier="batch", tokens_input=272_000, out=0)
    assert over == pytest.approx(272_001 / 1e6 * 8)
    assert at == pytest.approx(272_000 / 1e6 * 4)


def test_anthropic_fast_is_double_and_priority_tier_is_not(session):
    assert _cost(session, "anthropic", "opus-5.5") == pytest.approx(4 + 20)
    assert _cost(session, "anthropic", "opus-5.5", speed="fast", tier="standard") == (
        pytest.approx(8 + 40)
    )
    # service_tier="priority" with standard speed (the Priority Tier commitment).
    assert _cost(session, "anthropic", "opus-5.5", speed="standard", tier="priority") == (
        pytest.approx(4 + 20)
    )
    assert _cost(session, "anthropic", "fable-5.2", speed="fast") == pytest.approx(16 + 80)


def test_gpt_5_5_fast_is_two_and_a_half_times(session):
    assert _cost(session, "chatgpt", "gpt-5.5", speed="fast") == pytest.approx(12.5 + 75)


def test_a_tier_the_model_does_not_publish_bills_standard(session):
    # gpt-5.5-pro lists no Fast tier; gpt-5.3-codex lists no Batch tier.
    assert _cost(session, "chatgpt", "gpt-5.5-pro", speed="fast") == pytest.approx(30 + 180)
    assert _cost(session, "chatgpt", "gpt-5.3-codex", tier="batch") == pytest.approx(1.75 + 14)
    row = session.exec(
        select(ProviderPricing).where(ProviderPricing.model_id == "gpt-5.5-pro")
    ).one()
    assert missing_tier(row, "fast", None) == "fast"
    assert missing_tier(row, None, "batch") is None
    assert tier_multiplier(row, "fast", None) == 1.0


def test_untiered_events_cost_exactly_what_they_did(session):
    # Pinned to list prices ($ per M in + out), not to the calculator itself.
    for provider, model, list_price in (
        ("chatgpt", "gpt-6.3-astra", 8 + 40),
        ("anthropic", "opus-5.5", 4 + 20),
    ):
        assert _cost(session, provider, model) == pytest.approx(list_price)
        for speed, tier in (("standard", "standard"), (None, None), ("standard", "priority")):
            assert _cost(session, provider, model, speed=speed, tier=tier) == pytest.approx(
                list_price
            )


def test_cache_rates_scale_with_the_tier(session):
    b = compute_event_cost_breakdown(
        session,
        provider_id="chatgpt",
        model_id="gpt-6.3-astra",
        ts=TS,
        tokens_input=0,
        tokens_output=0,
        tokens_cache_read=100_000,
        tokens_cache_create=100_000,
        speed="fast",
    )
    assert b.cache_read == pytest.approx(0.1 * 0.80)
    assert b.cache_create == pytest.approx(0.1 * 20.0)


def test_resolve_event_cost_passes_the_tier_through(session):
    r = resolve_event_cost(
        session,
        provider_id="chatgpt",
        model_id="gpt-6.3-astra",
        ts=TS,
        tokens_input=100_000,
        tokens_output=0,
        tokens_cache_read=0,
        tokens_cache_create=0,
        billing_type="subscription",
        reported_cost=None,
        speed="fast",
        service_tier="priority",
    )
    assert r.cost_usd == pytest.approx(1.6)


@pytest.mark.parametrize("model", [("chatgpt", "gpt-6.3-astra"), ("anthropic", "opus-5.5")])
def test_sql_cost_agrees_with_python_for_every_tier(session, model):
    provider, model_id = model
    combos = [
        (None, None),
        ("standard", "standard"),
        ("fast", "priority"),
        ("fast", "standard"),
        ("standard", "priority"),
        ("standard", "batch"),
        ("fast", "batch"),
    ]
    n = 0
    for tokens in (1_000, 272_000, 272_001, 900_000):
        for i, (speed, tier) in enumerate(combos):
            session.add(
                UsageEvent(
                    provider_id=provider,
                    account_id="a",
                    event_id=f"{tokens}-{i}",
                    ts=TS,
                    kind="message",
                    model_id=model_id,
                    tokens_input=tokens,
                    tokens_output=5_000,
                    tokens_cache_read=0,
                    speed=speed,
                    service_tier=tier,
                    cost_usd=0.0,
                )
            )
            n += 1
    session.commit()
    row = session.exec(
        select(ProviderPricing).where(
            ProviderPricing.provider_id == provider, ProviderPricing.model_id == model_id
        )
    ).one()
    got = session.execute(
        sa_select(UsageEvent.speed, UsageEvent.service_tier, UsageEvent.tokens_input, sql_cost(row))
    ).all()
    assert len(got) == n
    for speed, tier, tokens, sql_total in got:
        expected = _cost(
            session, provider, model_id, speed=speed, tier=tier, tokens_input=tokens, out=5_000
        )
        assert sql_total == pytest.approx(expected, abs=2e-6), (speed, tier, tokens)


def test_every_multiplier_entry_has_a_seed_row():
    seeded = {(r["provider_id"], r["model_id"]) for r in PRICING_SEED}
    assert set(_TIER_MULTIPLIERS) <= seeded


def test_seed_backfills_onto_existing_rows_and_keeps_hand_set_ones(session):
    astra = session.exec(
        select(ProviderPricing).where(
            ProviderPricing.provider_id == "chatgpt",
            ProviderPricing.model_id == "gpt-6.3-astra",
        )
    ).one()
    sol = session.exec(
        select(ProviderPricing).where(
            ProviderPricing.provider_id == "chatgpt",
            ProviderPricing.model_id == "gpt-6.2-sol",
        )
    ).one()
    assert (astra.fast_multiplier, astra.batch_multiplier) == (2.0, 0.5)
    # Rows seeded before the columns existed: NULL, and a hand-tuned value.
    astra.fast_multiplier = astra.batch_multiplier = None
    sol.fast_multiplier = 3.0
    session.add(astra)
    session.add(sol)
    session.commit()
    assert seed_pricing_table(session) == []
    session.refresh(astra)
    session.refresh(sol)
    assert (astra.fast_multiplier, astra.batch_multiplier) == (2.0, 0.5)
    assert sol.fast_multiplier == 3.0


def test_init_db_migration_adds_the_columns_and_keeps_existing_rows():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    with engine.connect() as conn:
        conn.execute(text("ALTER TABLE provider_pricing DROP COLUMN fast_multiplier"))
        conn.execute(text("ALTER TABLE provider_pricing DROP COLUMN batch_multiplier"))
        conn.execute(
            text(
                "INSERT INTO provider_pricing (provider_id, model_id, effective_from, "
                "input_per_mtok, output_per_mtok, cache_read_per_mtok, cache_create_per_mtok, "
                "cache_create_1h_per_mtok) VALUES ('chatgpt', 'm', '2026-01-01', 1, 2, 3, 4, 0)"
            )
        )
        conn.commit()
        _add_columns_if_missing(conn)
        _add_columns_if_missing(conn)  # idempotent
        cols = {r[1] for r in conn.execute(text("PRAGMA table_info(provider_pricing)"))}
        assert {"fast_multiplier", "batch_multiplier"} <= cols
        row = conn.execute(
            text("SELECT input_per_mtok, fast_multiplier, batch_multiplier FROM provider_pricing")
        ).one()
        assert tuple(row) == (1.0, None, None)


def test_recost_repairs_a_fast_event_stored_at_the_standard_rate(session):
    """The repair path for events costed before the tiers existed."""
    for event_id, speed in (("fast", "fast"), ("std", "standard")):
        session.add(
            UsageEvent(
                provider_id="chatgpt",
                account_id="a",
                event_id=event_id,
                ts=TS,
                kind="message",
                model_id="gpt-6.3-astra",
                tokens_input=100_000,
                speed=speed,
                service_tier="priority" if speed == "fast" else "standard",
                cost_usd=0.8,
                cost_estimated_usd=0.8,
            )
        )
    session.commit()
    assert plan_recost(session, ["chatgpt"], estimate_only=True).updated == 1
    assert apply_recost(session, ["chatgpt"], estimate_only=True).updated == 1
    got = {e.event_id: e.cost_usd for e in session.exec(select(UsageEvent)).all()}
    assert got == {"fast": pytest.approx(1.6), "std": pytest.approx(0.8)}
    # Idempotent.
    assert plan_recost(session, ["chatgpt"], estimate_only=True).updated == 0
