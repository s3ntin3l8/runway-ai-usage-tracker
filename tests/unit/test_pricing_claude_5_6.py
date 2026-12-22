"""Sonnet 5.6 and Opus 5.6 price rows."""

from datetime import UTC, datetime

import pytest
from sqlmodel import Session, SQLModel, create_engine

from app.services.cost_calculator import compute_event_cost_breakdown, resolve_price_row
from app.services.model_normalization import normalize_anthropic_model
from app.services.pricing_seed import seed_pricing_table

TS = datetime(2026, 12, 22, tzinfo=UTC)


@pytest.fixture
def session():
    engine = create_engine("sqlite://")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as s:
        seed_pricing_table(s)
        yield s


@pytest.mark.parametrize(
    ("raw_id", "model_id", "rates", "fast", "batch"),
    [
        ("claude-opus-5-6", "opus-5.6", (4.00, 20.00, 0.20, 5.00, 8.00), 2.0, 0.5),
        ("claude-sonnet-5-6", "sonnet-5.6", (2.00, 10.00, 0.10, 2.50, 4.00), None, 0.5),
    ],
)
def test_claude_5_6_bills_at_its_own_row(session, raw_id, model_id, rates, fast, batch):
    """Not the bare `opus` ($5/$25) or `sonnet` ($3/$15) family fallback."""
    assert normalize_anthropic_model(raw_id) == model_id
    row = resolve_price_row(session, "anthropic", model_id, TS)
    assert row is not None
    assert row.model_id == model_id
    assert (
        row.input_per_mtok,
        row.output_per_mtok,
        row.cache_read_per_mtok,
        row.cache_create_per_mtok,
        row.cache_create_1h_per_mtok,
    ) == rates
    assert (row.fast_multiplier, row.batch_multiplier) == (fast, batch)


def test_opus_5_6_fast_mode_is_double(session):
    cost = compute_event_cost_breakdown(
        session,
        provider_id="anthropic",
        model_id="opus-5.6",
        ts=TS,
        tokens_input=1_000_000,
        tokens_output=1_000_000,
        tokens_cache_read=0,
        tokens_cache_create=0,
        speed="fast",
    )
    assert cost.input + cost.output == pytest.approx(8 + 40)
