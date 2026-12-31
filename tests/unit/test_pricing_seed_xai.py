"""Grok Build / xAI pricing rows and their long-context, Fast, and third-party behavior."""

from datetime import UTC, datetime

from sqlmodel import Session, SQLModel, create_engine, select
from sqlmodel.pool import StaticPool

from app.models.db import ProviderPricing
from app.services.cost_calculator import compute_event_cost, resolve_price_row
from app.services.pricing_seed import seed_pricing_table

TS = datetime.now(UTC)
IN_WINDOW = {
    "provider_id": "xai",
    "ts": TS,
    "tokens_output": 0,
    "tokens_cache_read": 0,
    "tokens_cache_create": 0,
    "tokens_reasoning": 0,
}


def _session() -> Session:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    session = Session(engine)
    seed_pricing_table(session)
    return session


def _row(session: Session, model_id: str) -> ProviderPricing | None:
    return session.exec(
        select(ProviderPricing).where(
            ProviderPricing.provider_id == "xai",
            ProviderPricing.model_id == model_id,
        )
    ).first()


def test_developer_models_seed_long_context_tiers():
    s = _session()
    row = _row(s, "grok-4.7")
    assert row is not None
    assert (row.input_per_mtok, row.output_per_mtok, row.cache_read_per_mtok) == (2.0, 6.0, 0.5)
    assert row.cache_create_per_mtok == 2.0
    assert row.long_prompt_threshold_tokens == 200_000
    assert (
        row.long_input_per_mtok,
        row.long_output_per_mtok,
        row.long_cache_read_per_mtok,
        row.long_cache_create_per_mtok,
    ) == (4.0, 12.0, 1.0, 4.0)
    grok45 = _row(s, "grok-4.5")
    assert grok45 is not None
    assert grok45.cache_read_per_mtok == 0.30
    assert (grok45.long_cache_read_per_mtok, grok45.long_output_per_mtok) == (0.60, 12.0)
    grok43 = _row(s, "grok-4.3")
    assert grok43 is not None
    assert (grok43.long_input_per_mtok, grok43.long_cache_read_per_mtok) == (2.5, 0.4)


def test_fast_variants_are_their_own_rows_with_their_own_long_tier():
    s = _session()
    fast = _row(s, "grok-4.7-fast")
    assert fast is not None
    assert (fast.input_per_mtok, fast.output_per_mtok, fast.cache_read_per_mtok) == (4.0, 12.0, 1.0)
    assert (fast.long_input_per_mtok, fast.long_output_per_mtok, fast.long_cache_read_per_mtok) == (
        6.0,
        18.0,
        1.5,
    )
    grok46 = _row(s, "grok-4.6-fast")
    assert grok46 is not None
    assert (grok46.input_per_mtok, grok46.output_per_mtok) == (4.0, 12.0)
    assert grok46.long_prompt_threshold_tokens is None
    grok45 = _row(s, "grok-4.5-fast")
    assert grok45 is not None
    assert (grok45.input_per_mtok, grok45.output_per_mtok) == (4.0, 18.0)


def test_grok_build_included_and_third_party_models_are_seeded():
    s = _session()
    composer = _row(s, "composer-2.5")
    assert composer is not None
    assert (composer.input_per_mtok, composer.cache_read_per_mtok, composer.output_per_mtok) == (
        0.5,
        0.2,
        2.5,
    )
    fast = _row(s, "composer-2.5-fast")
    assert fast is not None
    assert (fast.input_per_mtok, fast.cache_read_per_mtok, fast.output_per_mtok) == (3.0, 0.5, 15.0)
    sonnet = _row(s, "claude-sonnet-5-5")
    assert sonnet is not None
    assert (
        sonnet.input_per_mtok,
        sonnet.cache_create_per_mtok,
        sonnet.cache_read_per_mtok,
        sonnet.output_per_mtok,
    ) == (2.0, 2.5, 0.1, 10.0)
    gemini = _row(s, "gemini-3.1-pro")
    assert gemini is not None
    assert (gemini.input_per_mtok, gemini.cache_read_per_mtok, gemini.output_per_mtok) == (
        2.0,
        0.2,
        12.0,
    )
    assert gemini.cache_create_per_mtok == 2.0  # "-" billed at input rate, not free
    free = _row(s, "muse-ember-1-1")
    assert free is not None
    assert (free.input_per_mtok, free.output_per_mtok, free.cache_read_per_mtok) == (0.0, 0.0, 0.0)


def test_batch_discount_is_modeled_only_for_the_listed_developer_models():
    s = _session()
    row = _row(s, "grok-4.7")
    assert row is not None and row.batch_multiplier == 0.8 and row.fast_multiplier is None
    fast = _row(s, "grok-4.7-fast")
    assert fast is not None and fast.batch_multiplier is None
    composer = _row(s, "composer-2.5")
    assert composer is not None and composer.batch_multiplier is None


def test_existing_xai_row_gets_its_long_tier_backfilled():
    s = _session()
    row = _row(s, "grok-4.7")
    assert row is not None
    row.long_prompt_threshold_tokens = None
    row.long_input_per_mtok = None
    row.long_output_per_mtok = None
    row.long_cache_read_per_mtok = None
    row.long_cache_create_per_mtok = None
    s.add(row)
    s.commit()

    seed_pricing_table(s)
    s.expire_all()

    row = _row(s, "grok-4.7")
    assert row is not None
    assert row.long_prompt_threshold_tokens == 200_000
    assert (row.long_input_per_mtok, row.long_output_per_mtok) == (4.0, 12.0)
    assert row.long_cache_create_1h_per_mtok is None


def test_short_prompt_uses_standard_rates():
    s = _session()
    cost = compute_event_cost(
        s,
        provider_id="xai",
        model_id="grok-4.7",
        ts=TS,
        tokens_input=100_000,
        tokens_output=10_000,
        tokens_cache_read=0,
        tokens_cache_create=0,
    )
    assert cost == 0.26


def test_prompt_over_the_threshold_bills_the_whole_request_long():
    s = _session()
    cost = compute_event_cost(
        s,
        provider_id="xai",
        model_id="grok-4.7",
        ts=TS,
        tokens_input=200_001,
        tokens_output=10_000,
        tokens_cache_read=0,
        tokens_cache_create=0,
    )
    assert cost == 0.800004 + 0.12


def test_fast_variant_long_prompt_uses_its_explicit_long_rates():
    s = _session()
    cost = compute_event_cost(
        s,
        provider_id="xai",
        model_id="grok-4.7-fast",
        ts=TS,
        tokens_input=300_000,
        tokens_output=10_000,
        tokens_cache_read=0,
        tokens_cache_create=0,
    )
    assert cost == 1.8 + 0.18


def test_normalized_third_party_model_prices_from_the_grok_build_rows():
    s = _session()
    cost = compute_event_cost(s, model_id="claude-sonnet-5-5", **IN_WINDOW, tokens_input=1_000_000)
    assert cost == 2.0


def test_batch_tier_applies_20_percent_off_for_a_listed_model():
    s = _session()
    cost = compute_event_cost(
        s,
        provider_id="xai",
        model_id="grok-4.7",
        ts=TS,
        tokens_input=100_000,
        tokens_output=0,
        tokens_cache_read=0,
        tokens_cache_create=0,
        service_tier="batch",
    )
    assert cost == 0.16


def test_auto_bot_and_voice_models_have_no_invented_price():
    s = _session()
    for model_id in (
        "auto",
        "grok-bot-default",
        "grok-bot-voice-copy",
        "grok-voice-3.0",
        "jev-1.14.0",
    ):
        assert resolve_price_row(s, "xai", model_id, TS) is None, f"{model_id} must stay unpriced"
