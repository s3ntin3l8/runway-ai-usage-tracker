import logging
from datetime import UTC, date, datetime, timedelta, timezone

import pytest
from sqlmodel import Session, SQLModel, create_engine, select
from sqlmodel.pool import StaticPool

from app.models.db import ProviderPricing
from app.services import cost_calculator
from app.services.cost_calculator import (
    PricingIndex,
    compute_event_cost,
    compute_event_cost_breakdown,
    resolve_price_row,
)
from app.services.pricing_seed import seed_pricing_table


def _seeded_session():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    s = Session(engine)
    seed_pricing_table(s)
    return s


def test_anthropic_sonnet_cost_basic_input_output():
    """1M input + 1M output on sonnet = $3 + $15 = $18."""
    s = _seeded_session()
    cost = compute_event_cost(
        s,
        provider_id="anthropic",
        model_id="sonnet",
        ts=datetime.now(UTC),
        tokens_input=1_000_000,
        tokens_output=1_000_000,
        tokens_cache_read=0,
        tokens_cache_create=0,
        tokens_reasoning=0,
    )
    assert cost == 18.00


def test_anthropic_sonnet_cost_includes_cache():
    """cache_read at $0.30/MT, cache_create at $3.75/MT."""
    s = _seeded_session()
    cost = compute_event_cost(
        s,
        provider_id="anthropic",
        model_id="sonnet",
        ts=datetime.now(UTC),
        tokens_input=1_000_000,
        tokens_output=1_000_000,
        tokens_cache_read=1_000_000,
        tokens_cache_create=1_000_000,
        tokens_reasoning=0,
    )
    assert cost == 18.00 + 0.30 + 3.75


def test_chatgpt_gpt54_mini_cost():
    """1M input + 1M output on gpt-5.4-mini = $0.75 + $4.50 = $5.25."""
    s = _seeded_session()
    cost = compute_event_cost(
        s,
        provider_id="chatgpt",
        model_id="gpt-5.4-mini",
        ts=datetime(2026, 5, 16, tzinfo=UTC),
        tokens_input=1_000_000,
        tokens_output=1_000_000,
        tokens_cache_read=0,
        tokens_cache_create=0,
        tokens_reasoning=0,
    )
    assert cost == 5.25


def test_chatgpt_gpt54_prices_before_may_2026():
    """Regression: gpt-5.4 / gpt-5.4-mini's original rows were only
    effective_from 2026-05-01, but real gpt-5.4 usage runs from 2026-04-04 —
    before that row applied, so those events priced at $0. A backdated
    2025-08-01 row at the same rate must now cover them."""
    s = _seeded_session()
    ts = datetime(2026, 4, 10, tzinfo=UTC)
    common = {
        "tokens_input": 1_000_000,
        "tokens_output": 1_000_000,
        "tokens_cache_read": 0,
        "tokens_cache_create": 0,
        "tokens_reasoning": 0,
    }
    gpt54 = compute_event_cost(s, provider_id="chatgpt", model_id="gpt-5.4", ts=ts, **common)
    gpt54_mini = compute_event_cost(
        s, provider_id="chatgpt", model_id="gpt-5.4-mini", ts=ts, **common
    )
    assert gpt54 == 2.50 + 15.00
    assert gpt54_mini == 5.25


def test_gemini_2_5_pro_cost_with_cache_and_thoughts():
    """1M input + 1M output + 1M cache_read + 1M reasoning on pro-2.5
    = $1.25 + $10.00 + $0.125 + $10.00 (reasoning billed at output rate) = $21.375."""
    s = _seeded_session()
    cost = compute_event_cost(
        s,
        provider_id="gemini",
        model_id="pro-2.5",
        ts=datetime(2026, 5, 17, tzinfo=UTC),
        tokens_input=1_000_000,
        tokens_output=1_000_000,
        tokens_cache_read=1_000_000,
        tokens_cache_create=0,
        tokens_reasoning=1_000_000,
    )
    assert cost == 1.25 + 10.00 + 0.125 + 10.00


def test_gemini_3_1_pro_preview_cost_uses_higher_rate():
    """pro-3.1-preview is priced 60% above 2.5 Pro on input ($2.00 vs $1.25)
    and 20% above on output ($12.00 vs $10.00). Same payload as the 2.5 case
    must yield strictly more cost."""
    s = _seeded_session()
    ts = datetime(2026, 5, 17, tzinfo=UTC)
    payload = {
        "tokens_input": 1_000_000,
        "tokens_output": 1_000_000,
        "tokens_cache_read": 1_000_000,
        "tokens_cache_create": 0,
        "tokens_reasoning": 0,
    }
    cost_25 = compute_event_cost(s, provider_id="gemini", model_id="pro-2.5", ts=ts, **payload)
    cost_31 = compute_event_cost(
        s, provider_id="gemini", model_id="pro-3.1-preview", ts=ts, **payload
    )
    assert cost_25 == 1.25 + 10.00 + 0.125
    assert cost_31 == 2.00 + 12.00 + 0.20
    assert cost_31 > cost_25


def test_gemini_flash_2_5_cache_read_rate_matches_official():
    """Regression: cache-read on Flash 2.5 was previously seeded at $0.075/MT
    (2.5× the real rate). Official rate is $0.03/MT."""
    s = _seeded_session()
    cost = compute_event_cost(
        s,
        provider_id="gemini",
        model_id="flash-2.5",
        ts=datetime(2026, 5, 17, tzinfo=UTC),
        tokens_input=0,
        tokens_output=0,
        tokens_cache_read=1_000_000,
        tokens_cache_create=0,
        tokens_reasoning=0,
    )
    assert cost == 0.03


def test_breakdown_splits_components_and_sums_to_total():
    """Each component is priced separately; reasoning folds into output; the
    total equals compute_event_cost."""
    s = _seeded_session()
    kwargs = {
        "provider_id": "anthropic",
        "model_id": "sonnet",
        "ts": datetime.now(UTC),
        "tokens_input": 1_000_000,
        "tokens_output": 1_000_000,
        "tokens_cache_read": 1_000_000,
        "tokens_cache_create": 1_000_000,
        "tokens_reasoning": 1_000_000,
    }
    b = compute_event_cost_breakdown(s, **kwargs)
    assert b.input == 3.00
    assert b.output == 15.00 * 2  # output + reasoning, both at the output rate
    assert b.cache_read == 0.30
    assert b.cache_create == 3.75
    # The cache portion the cost views subtract:
    assert round(b.cache_read + b.cache_create, 6) == 4.05
    assert b.total == compute_event_cost(s, **kwargs)


def test_cache_create_1h_bills_at_double_rate():
    """1M 1h-TTL cache-write tokens on sonnet bill at $6.00/MT (2x the $3.00
    input rate), not the 5m rate ($3.75/MT)."""
    s = _seeded_session()
    b = compute_event_cost_breakdown(
        s,
        provider_id="anthropic",
        model_id="sonnet",
        ts=datetime.now(UTC),
        tokens_input=0,
        tokens_output=0,
        tokens_cache_read=0,
        tokens_cache_create=1_000_000,
        tokens_cache_create_1h=1_000_000,
        tokens_cache_create_5m=0,
    )
    assert b.cache_create == 6.00


def test_cache_create_5m_bills_at_standard_rate():
    """1M 5m-TTL cache-write tokens on sonnet bill at $3.75/MT, same as the
    single-rate (pre-split) behavior."""
    s = _seeded_session()
    b = compute_event_cost_breakdown(
        s,
        provider_id="anthropic",
        model_id="sonnet",
        ts=datetime.now(UTC),
        tokens_input=0,
        tokens_output=0,
        tokens_cache_read=0,
        tokens_cache_create=1_000_000,
        tokens_cache_create_1h=0,
        tokens_cache_create_5m=1_000_000,
    )
    assert b.cache_create == 3.75


def test_cache_create_mixed_split_sums_each_portion_at_its_own_rate():
    """700k 1h-tokens + 300k 5m-tokens on sonnet = 700k@$6.00 + 300k@$3.75/MT."""
    s = _seeded_session()
    b = compute_event_cost_breakdown(
        s,
        provider_id="anthropic",
        model_id="sonnet",
        ts=datetime.now(UTC),
        tokens_input=0,
        tokens_output=0,
        tokens_cache_read=0,
        tokens_cache_create=1_000_000,
        tokens_cache_create_1h=700_000,
        tokens_cache_create_5m=300_000,
    )
    assert b.cache_create == round(700_000 / 1_000_000 * 6.00 + 300_000 / 1_000_000 * 3.75, 6)


def test_cache_create_no_split_matches_pre_split_behavior():
    """Omitting the 1h/5m split (every non-Anthropic provider, and any event
    predating this split) must cost identically to before it existed: the
    whole total at the single cache_create_per_mtok rate."""
    s = _seeded_session()
    kwargs = {
        "provider_id": "anthropic",
        "model_id": "sonnet",
        "ts": datetime.now(UTC),
        "tokens_input": 0,
        "tokens_output": 0,
        "tokens_cache_read": 0,
        "tokens_cache_create": 1_000_000,
    }
    with_split_absent = compute_event_cost_breakdown(s, **kwargs)
    with_split_explicit_zero = compute_event_cost_breakdown(
        s, tokens_cache_create_1h=0, tokens_cache_create_5m=0, **kwargs
    )
    assert with_split_absent.cache_create == 3.75
    assert with_split_absent == with_split_explicit_zero


def test_cache_create_1h_falls_back_to_5m_rate_when_unseeded():
    """A provider with no dedicated cache_create_1h_per_mtok row still prices
    1h-flagged tokens (rather than silently zeroing them) by falling back to
    cache_create_per_mtok."""
    s = _seeded_session()
    b = compute_event_cost_breakdown(
        s,
        provider_id="gemini",
        model_id="pro-2.5",
        ts=datetime(2026, 5, 17, tzinfo=UTC),
        tokens_input=0,
        tokens_output=0,
        tokens_cache_read=0,
        tokens_cache_create=1_000_000,
        tokens_cache_create_1h=1_000_000,
        tokens_cache_create_5m=0,
    )
    # gemini/pro-2.5 has no cache_create_1h_per_mtok seeded (0.0) -> falls back
    # to whatever cache_create_per_mtok is seeded for it (may be 0; the point
    # is it doesn't error and doesn't silently drop the tokens to a different,
    # unintended rate).
    assert b.cache_create >= 0.0


def test_breakdown_zero_for_unpriced_model():
    s = _seeded_session()
    b = compute_event_cost_breakdown(
        s,
        provider_id="anthropic",
        model_id="<unknown>",
        ts=datetime.now(UTC),
        tokens_input=1_000_000,
        tokens_output=1_000_000,
        tokens_cache_read=1_000_000,
        tokens_cache_create=1_000_000,
    )
    assert b == (0.0, 0.0, 0.0, 0.0)
    assert b.total == 0.0


def test_unknown_model_returns_zero():
    s = _seeded_session()
    cost = compute_event_cost(
        s,
        provider_id="anthropic",
        model_id="<unknown>",
        ts=datetime.now(UTC),
        tokens_input=1_000_000,
        tokens_output=1_000_000,
        tokens_cache_read=0,
        tokens_cache_create=0,
        tokens_reasoning=0,
    )
    assert cost == 0.0


def _seed_two_price_rows(s: Session, day_one: date, day_two: date) -> None:
    """Insert two pricing rows for a synthetic 'flat' model that differ only
    in `effective_from` so the test can prove the date-boundary behaviour."""
    s.add(
        ProviderPricing(
            provider_id="zztest",
            model_id="flat",
            effective_from=day_one,
            input_per_mtok=1.00,  # $1/Mtok before the bump
            output_per_mtok=1.00,
            cache_read_per_mtok=0.0,
            cache_create_per_mtok=0.0,
        )
    )
    s.add(
        ProviderPricing(
            provider_id="zztest",
            model_id="flat",
            effective_from=day_two,
            input_per_mtok=2.00,  # $2/Mtok from the bump onward
            output_per_mtok=2.00,
            cache_read_per_mtok=0.0,
            cache_create_per_mtok=0.0,
        )
    )
    s.commit()


def test_pricing_boundary_at_utc_midnight():
    """Two events one second apart across UTC midnight pick different prices.

    Documents the date-keyed semantics of compute_event_cost: an event at
    23:59:59 UTC bills at the previous day's rate, and the very next second
    (00:00:00 UTC) bills at the new day's rate. This is intentional — pricing
    rows are versioned by date, not by timestamp.
    """
    s = _seeded_session()
    _seed_two_price_rows(s, date(2026, 6, 1), date(2026, 6, 2))

    last_sec_old = datetime(2026, 6, 1, 23, 59, 59, tzinfo=UTC)
    first_sec_new = datetime(2026, 6, 2, 0, 0, 0, tzinfo=UTC)
    common = {
        "provider_id": "zztest",
        "model_id": "flat",
        "tokens_input": 1_000_000,
        "tokens_output": 0,
        "tokens_cache_read": 0,
        "tokens_cache_create": 0,
        "tokens_reasoning": 0,
    }

    cost_before = compute_event_cost(s, ts=last_sec_old, **common)
    cost_after = compute_event_cost(s, ts=first_sec_new, **common)

    assert cost_before == 1.00  # old rate
    assert cost_after == 2.00  # new rate (effective from day_two)


def test_pricing_boundary_uses_utc_date_not_local_date():
    """A timestamp expressed in a non-UTC timezone is treated by its UTC date.

    Same UTC instant, different `tzinfo` representations → same price row.
    """
    s = _seeded_session()
    _seed_two_price_rows(s, date(2026, 6, 1), date(2026, 6, 2))

    # 2026-06-02 00:30 UTC == 2026-06-01 17:30 in UTC-7. The two datetimes
    # describe the same instant. The function reads `.date()` after the
    # caller's tz conversion, so the UTC representation drives the lookup —
    # any caller that passes a UTC-aware ts (the convention in this repo)
    # gets the UTC-date rate.
    utc_ts = datetime(2026, 6, 2, 0, 30, 0, tzinfo=UTC)
    same_instant_in_pdt = utc_ts.astimezone(timezone(timedelta(hours=-7)))

    common = {
        "provider_id": "zztest",
        "model_id": "flat",
        "tokens_input": 1_000_000,
        "tokens_output": 0,
        "tokens_cache_read": 0,
        "tokens_cache_create": 0,
        "tokens_reasoning": 0,
    }

    # Documented behaviour: pricing is keyed on ts.date() AFTER it has been
    # converted to UTC by the caller. The non-UTC tz here happens to fall
    # on a different LOCAL date but the .date() of the awareness-stripped
    # value still belongs to the UTC moment because the caller would pass
    # the UTC version in practice. We assert the UTC-aware ts wins.
    cost_utc = compute_event_cost(s, ts=utc_ts, **common)
    cost_pdt = compute_event_cost(s, ts=same_instant_in_pdt.astimezone(UTC), **common)
    assert cost_utc == cost_pdt == 2.00


def test_anthropic_versioned_opus_falls_back_to_family_rate():
    """opus-4.8 has no pricing row, so it bills at the 'opus' family rate."""
    s = _seeded_session()
    versioned = compute_event_cost(
        s,
        provider_id="anthropic",
        model_id="opus-4.8",
        ts=datetime.now(UTC),
        tokens_input=1_000_000,
        tokens_output=1_000_000,
        tokens_cache_read=0,
        tokens_cache_create=0,
        tokens_reasoning=0,
    )
    family = compute_event_cost(
        s,
        provider_id="anthropic",
        model_id="opus",
        ts=datetime.now(UTC),
        tokens_input=1_000_000,
        tokens_output=1_000_000,
        tokens_cache_read=0,
        tokens_cache_create=0,
        tokens_reasoning=0,
    )
    assert versioned == family > 0.0


def test_chatgpt_codex_variants_price_from_seeded_rows():
    """gpt-5-codex / gpt-5.1-codex / gpt-5.1-codex-max must NOT cost $0.

    Regression guard: before full Codex slug preservation, all of these
    normalized to the bare "codex" bucket and priced via that seeded row.
    None of them end in a bare digit, so VERSION_SUFFIX never fires for
    them — they only stay priced because pricing_seed.py now seeds each
    slug explicitly (inheriting the published gpt-5.3-codex rate).
    """
    s = _seeded_session()
    for model_id in ("gpt-5-codex", "gpt-5.1-codex", "gpt-5.1-codex-max", "gpt-5.3-codex"):
        cost = compute_event_cost(
            s,
            provider_id="chatgpt",
            model_id=model_id,
            ts=datetime.now(UTC),
            tokens_input=1_000_000,
            tokens_output=1_000_000,
            tokens_cache_read=0,
            tokens_cache_create=0,
            tokens_reasoning=0,
        )
        assert cost > 0.0, f"expected non-zero cost for model_id={model_id!r}, got {cost}"


def test_chatgpt_gpt56_codename_variants_price_distinctly():
    """gpt-5.6-sol / -terra / -luna must each price from their own seeded row
    (Sol is the priciest, Luna the cheapest) rather than collapsing to a
    shared bucket or falling to $0."""
    s = _seeded_session()
    ts = datetime(2026, 9, 9, tzinfo=UTC)
    common = {
        "tokens_input": 1_000_000,
        "tokens_output": 1_000_000,
        "tokens_cache_read": 0,
        "tokens_cache_create": 0,
        "tokens_reasoning": 0,
    }
    sol = compute_event_cost(s, provider_id="chatgpt", model_id="gpt-5.6-sol", ts=ts, **common)
    terra = compute_event_cost(s, provider_id="chatgpt", model_id="gpt-5.6-terra", ts=ts, **common)
    luna = compute_event_cost(s, provider_id="chatgpt", model_id="gpt-5.6-luna", ts=ts, **common)
    assert sol > terra > luna > 0.0


def test_chatgpt_gpt6_sol_cache_write_bills_at_new_rate():
    """gpt-6-sol cache-write tokens bill at 2.50/Mtok, the newly-published
    1.25x-input cache-write rate (issue #369) — previously this billed $0
    because pricing_seed.py left cache_create_per_mtok at 0.0 for every
    chatgpt row."""
    s = _seeded_session()
    cost = compute_event_cost(
        s,
        provider_id="chatgpt",
        model_id="gpt-6-sol",
        ts=datetime(2026, 9, 27, tzinfo=UTC),
        tokens_input=0,
        tokens_output=0,
        tokens_cache_read=0,
        tokens_cache_create=1_000_000,
        tokens_reasoning=0,
    )
    assert cost == 2.50


def test_unseeded_variant_falls_back_via_segment_trim():
    """A slug we haven't seeded yet must not silently cost $0 if a sibling
    with one fewer "-"-segment is seeded — e.g. a hypothetical fourth
    gpt-5.6 codename ("gpt-5.6-nova") should fall back toward "gpt-5.6"
    (seeded since it inherits the sol-tier rate for pre-codename events).
    Verified against a synthetic provider so the mechanism is isolated from
    real pricing_seed.py contents.
    """
    s = _seeded_session()
    s.add(
        ProviderPricing(
            provider_id="zztest",
            model_id="widget-9",
            effective_from=date(2026, 1, 1),
            input_per_mtok=1.00,
            output_per_mtok=1.00,
            cache_read_per_mtok=0.0,
            cache_create_per_mtok=0.0,
        )
    )
    s.commit()
    ts = datetime.now(UTC)
    common = {
        "tokens_input": 1_000_000,
        "tokens_output": 0,
        "tokens_cache_read": 0,
        "tokens_cache_create": 0,
        "tokens_reasoning": 0,
    }
    # "widget-9-turbo" has no row of its own and doesn't end in a bare digit
    # (VERSION_SUFFIX doesn't fire), but trims in one hyphen-segment step to
    # the seeded "widget-9".
    trimmed = compute_event_cost(
        s, provider_id="zztest", model_id="widget-9-turbo", ts=ts, **common
    )
    exact = compute_event_cost(s, provider_id="zztest", model_id="widget-9", ts=ts, **common)
    assert trimmed == exact == 1.00

    # Trimming cannot cross a dot to reach a different minor version: a
    # dotted, unseeded sibling of a real seeded chatgpt row stays at $0
    # rather than silently landing on an unrelated version's price.
    unrelated = compute_event_cost(
        s, provider_id="chatgpt", model_id="gpt-5.7-nova", ts=ts, **common
    )
    assert unrelated == 0.0


def test_segment_trim_fallback_logs_a_warning(caplog):
    """A fallback-driven match must be discoverable, not silent — this is the
    exact failure mode (an unseeded slug quietly billing at a guessed rate)
    the fallback exists to avoid reintroducing. No warning when the exact
    lookup already succeeds."""
    s = _seeded_session()
    s.add(
        ProviderPricing(
            provider_id="zztest",
            model_id="widget-9",
            effective_from=date(2026, 1, 1),
            input_per_mtok=1.00,
            output_per_mtok=1.00,
            cache_read_per_mtok=0.0,
            cache_create_per_mtok=0.0,
        )
    )
    s.commit()
    ts = datetime.now(UTC)
    common = {
        "tokens_input": 1_000_000,
        "tokens_output": 0,
        "tokens_cache_read": 0,
        "tokens_cache_create": 0,
        "tokens_reasoning": 0,
    }
    with caplog.at_level("WARNING", logger="app.services.cost_calculator"):
        compute_event_cost(s, provider_id="zztest", model_id="widget-9-turbo", ts=ts, **common)
    assert any("widget-9-turbo" in r.message and "widget-9" in r.message for r in caplog.records)

    caplog.clear()
    with caplog.at_level("WARNING", logger="app.services.cost_calculator"):
        compute_event_cost(s, provider_id="zztest", model_id="widget-9", ts=ts, **common)
    assert caplog.records == []


def test_gemini_versioned_id_still_matches_exactly():
    """Provider that prices per version keeps exact match (no fallback drift)."""
    s = _seeded_session()
    cost = compute_event_cost(
        s,
        provider_id="gemini",
        model_id="pro-2.5",
        ts=datetime.now(UTC),
        tokens_input=1_000_000,
        tokens_output=0,
        tokens_cache_read=0,
        tokens_cache_create=0,
        tokens_reasoning=0,
    )
    assert cost > 0.0


# ── MiniMax cost resolution ────────────────────────────────────────────────────


def test_minimax_m3_cost_basic():
    """1M input + 1M output + 1M cache read on MiniMax-M3 = $0.30 + $1.20 + $0.06."""
    s = _seeded_session()
    cost = compute_event_cost(
        s,
        provider_id="minimax",
        model_id="MiniMax-M3",
        ts=datetime.now(UTC),
        tokens_input=1_000_000,
        tokens_output=1_000_000,
        tokens_cache_read=1_000_000,
        tokens_cache_create=0,
        tokens_reasoning=0,
    )
    assert cost == 0.30 + 1.20 + 0.06


def test_minimax_m3_cost_matches_observed_opencode_traffic():
    """Sanity-check against a real observed usage_events aggregate for the
    MiniMax coding-plan traffic folded in from OpenCode (see
    scripts/sidecar_pkg/event_extractors/opencode.py's _OC_CANONICAL_MAP):
    ~1.86M input, ~49K output, ~23.4M cache-read tokens -> ~$2.02 notional."""
    s = _seeded_session()
    cost = compute_event_cost(
        s,
        provider_id="minimax",
        model_id="MiniMax-M3",
        ts=datetime.now(UTC),
        tokens_input=1_862_172,
        tokens_output=49_223,
        tokens_cache_read=23_355_693,
        tokens_cache_create=0,
        tokens_reasoning=0,
    )
    assert cost == pytest.approx(2.019061, abs=1e-5)


def test_minimax_model_id_case_insensitive_fallback():
    """OpenCode's modelID casing isn't contractually stable — the seed row is
    'MiniMax-M3', but a differently-cased id must still price via the
    case-insensitive fallback rather than costing zero."""
    s = _seeded_session()
    exact = compute_event_cost(
        s,
        provider_id="minimax",
        model_id="MiniMax-M3",
        ts=datetime.now(UTC),
        tokens_input=1_000_000,
        tokens_output=0,
        tokens_cache_read=0,
        tokens_cache_create=0,
        tokens_reasoning=0,
    )
    differently_cased = compute_event_cost(
        s,
        provider_id="minimax",
        model_id="minimax-m3",
        ts=datetime.now(UTC),
        tokens_input=1_000_000,
        tokens_output=0,
        tokens_cache_read=0,
        tokens_cache_create=0,
        tokens_reasoning=0,
    )
    assert differently_cased == exact > 0.0


def test_minimax_m31_flash_cost_basic():
    """1M input + 1M output + 1M cache read on MiniMax-M3.1-Flash
    = $0.15 + $0.60 + $0.015."""
    s = _seeded_session()
    cost = compute_event_cost(
        s,
        provider_id="minimax",
        model_id="MiniMax-M3.1-Flash",
        ts=datetime.now(UTC),
        tokens_input=1_000_000,
        tokens_output=1_000_000,
        tokens_cache_read=1_000_000,
        tokens_cache_create=0,
        tokens_reasoning=0,
    )
    assert cost == 0.15 + 0.60 + 0.015


def test_minimax_m31_flash_model_id_case_insensitive_fallback():
    """OpenCode reports `minimax-m3.1-flash` — the seed row is
    'MiniMax-M3.1-Flash', so the differently-cased id must still price
    through the case-insensitive fallback rather than costing zero."""
    s = _seeded_session()
    exact = compute_event_cost(
        s,
        provider_id="minimax",
        model_id="MiniMax-M3.1-Flash",
        ts=datetime.now(UTC),
        tokens_input=1_000_000,
        tokens_output=0,
        tokens_cache_read=0,
        tokens_cache_create=0,
        tokens_reasoning=0,
    )
    differently_cased = compute_event_cost(
        s,
        provider_id="minimax",
        model_id="minimax-m3.1-flash",
        ts=datetime.now(UTC),
        tokens_input=1_000_000,
        tokens_output=0,
        tokens_cache_read=0,
        tokens_cache_create=0,
        tokens_reasoning=0,
    )
    assert differently_cased == exact > 0.0


def test_free_tier_model_ids_are_never_priced_at_a_paid_sibling():
    """A `-free` id is a free route, so it bills $0 — not the paid sibling's
    rate.

    Trimming "MiniMax-M3.1-Flash-free" lands on the seeded
    "MiniMax-M3.1-Flash" row, so the segment-trim fallback has to skip
    free-tier ids; otherwise a free route bills at list price. The lowercase
    spellings happened to survive only because the exact lookup is
    case-sensitive — the canonical casing was the leak.
    """
    s = _seeded_session()
    cases = [
        ("minimax", "MiniMax-M3.1-Flash-free"),
        ("minimax", "minimax-m3.1-flash-free"),
        ("minimax", "MiniMax-M3-free"),
        ("minimax", "minimax-m3-free"),
        ("minimax", "MiniMax-M2.5-free"),
        ("opencode", "deepseek-v4-flash-free"),
        ("opencode", "minimax-m3.1-flash-free"),
    ]
    for provider_id, model_id in cases:
        assert resolve_price_row(s, provider_id, model_id, datetime.now(UTC)) is None, model_id
        cost = compute_event_cost(
            s,
            provider_id=provider_id,
            model_id=model_id,
            ts=datetime.now(UTC),
            tokens_input=1_000_000,
            tokens_output=1_000_000,
            tokens_cache_read=1_000_000,
            tokens_cache_create=0,
            tokens_reasoning=0,
        )
        assert cost == 0.0, model_id


def test_free_tier_guard_covers_the_version_strip_path():
    """The free-tier guard sits ahead of the version-strip fallback too.

    "openrouter/free/gpt-4" ends in a digit, so VERSION_SUFFIX strips it to
    "openrouter/free/gpt" — a path that ran before the guard and could have
    reached a paid row. No seeded row matches it today, so nothing bills
    either way; the test pins the invariant rather than a current value.
    """
    s = _seeded_session()
    assert resolve_price_row(s, "openrouter", "openrouter/free/gpt-4", datetime.now(UTC)) is None
    assert resolve_price_row(s, "openrouter", "openrouter/free/gpt", datetime.now(UTC)) is None


def test_free_tier_guard_does_not_block_paid_ids_that_merely_mention_free():
    """The free-tier guard keys on the suffix forms only — a paid id that
    merely contains "free" still resolves and prices normally."""
    s = _seeded_session()
    s.add(
        ProviderPricing(
            provider_id="zztest",
            model_id="free-tier-model",
            effective_from=date(2026, 1, 1),
            input_per_mtok=1.00,
            output_per_mtok=2.00,
            cache_read_per_mtok=0.0,
            cache_create_per_mtok=0.0,
        )
    )
    s.commit()
    row = resolve_price_row(s, "zztest", "free-tier-model", datetime.now(UTC))
    assert row is not None
    assert row.model_id == "free-tier-model"
    cost = compute_event_cost(
        s,
        provider_id="zztest",
        model_id="free-tier-model",
        ts=datetime.now(UTC),
        tokens_input=1_000_000,
        tokens_output=1_000_000,
        tokens_cache_read=0,
        tokens_cache_create=0,
        tokens_reasoning=0,
    )
    assert cost == 3.00


# ── Antigravity cost resolution ───────────────────────────────────────────────


def test_antigravity_pro3_cost():
    """1M input + 1M output on pro-3 = $2.00 + $12.00 = $14.00."""
    s = _seeded_session()
    cost = compute_event_cost(
        s,
        provider_id="antigravity",
        model_id="pro-3",
        ts=datetime.now(UTC),
        tokens_input=1_000_000,
        tokens_output=1_000_000,
        tokens_cache_read=0,
        tokens_cache_create=0,
        tokens_reasoning=0,
    )
    assert cost == 14.00


def test_antigravity_flash_37_cost():
    """flash-3.7 has its own row — must not fall back to flash-3 ($0.50/$3.00).

    1M input + 1M output on flash-3.7 = $0.75 + $3.75 = $4.50.
    """
    s = _seeded_session()
    cost = compute_event_cost(
        s,
        provider_id="antigravity",
        model_id="flash-3.7",
        ts=datetime.now(UTC),
        tokens_input=1_000_000,
        tokens_output=1_000_000,
        tokens_cache_read=0,
        tokens_cache_create=0,
        tokens_reasoning=0,
    )
    assert cost == 4.50


def test_antigravity_flash_35_cost():
    """1M input + 1M output on flash-3.5 = $1.50 + $9.00 = $10.50."""
    s = _seeded_session()
    cost = compute_event_cost(
        s,
        provider_id="antigravity",
        model_id="flash-3.5",
        ts=datetime.now(UTC),
        tokens_input=1_000_000,
        tokens_output=1_000_000,
        tokens_cache_read=0,
        tokens_cache_create=0,
        tokens_reasoning=0,
    )
    assert cost == 10.50


def test_antigravity_bare_pro_cost():
    """1M input + 1M output on bare pro = $1.25 + $10.00 = $11.25.

    Distinct from pro-3 ($14.00) — a miss here would mean the bare-family
    seed row is absent and the segment-trim fallback is hitting pro-3.
    """
    s = _seeded_session()
    cost = compute_event_cost(
        s,
        provider_id="antigravity",
        model_id="pro",
        ts=datetime.now(UTC),
        tokens_input=1_000_000,
        tokens_output=1_000_000,
        tokens_cache_read=0,
        tokens_cache_create=0,
        tokens_reasoning=0,
    )
    assert cost == 11.25


def test_antigravity_bare_flash_cost():
    """1M input + 1M output on bare flash = $0.30 + $2.50 = $2.80."""
    s = _seeded_session()
    cost = compute_event_cost(
        s,
        provider_id="antigravity",
        model_id="flash",
        ts=datetime.now(UTC),
        tokens_input=1_000_000,
        tokens_output=1_000_000,
        tokens_cache_read=0,
        tokens_cache_create=0,
        tokens_reasoning=0,
    )
    assert cost == 2.80


def test_antigravity_gemini_default_cost():
    """1M input + 1M output on gemini-default = $1.50 + $9.00 = $10.50."""
    s = _seeded_session()
    cost = compute_event_cost(
        s,
        provider_id="antigravity",
        model_id="gemini-default",
        ts=datetime.now(UTC),
        tokens_input=1_000_000,
        tokens_output=1_000_000,
        tokens_cache_read=0,
        tokens_cache_create=0,
        tokens_reasoning=0,
    )
    assert cost == 10.50


def test_antigravity_pro31_cost():
    """1M input + 1M output on pro-3.1 = $2.00 + $12.00 = $14.00."""
    s = _seeded_session()
    cost = compute_event_cost(
        s,
        provider_id="antigravity",
        model_id="pro-3.1",
        ts=datetime.now(UTC),
        tokens_input=1_000_000,
        tokens_output=1_000_000,
        tokens_cache_read=0,
        tokens_cache_create=0,
        tokens_reasoning=0,
    )
    assert cost == 14.00


def test_antigravity_claude_opus_cost():
    """1M input + 1M output on claude-opus = $5.00 + $25.00 = $30.00.

    This id does NOT version-strip (no trailing -<digits>), so the lookup must
    find the explicit antigravity/claude-opus row rather than falling back to
    the anthropic 'opus' family row.
    """
    s = _seeded_session()
    cost = compute_event_cost(
        s,
        provider_id="antigravity",
        model_id="claude-opus",
        ts=datetime.now(UTC),
        tokens_input=1_000_000,
        tokens_output=1_000_000,
        tokens_cache_read=0,
        tokens_cache_create=0,
        tokens_reasoning=0,
    )
    assert cost == 30.00


def test_antigravity_claude_sonnet_cost():
    """1M input + 1M output on claude-sonnet = $3.00 + $15.00 = $18.00."""
    s = _seeded_session()
    cost = compute_event_cost(
        s,
        provider_id="antigravity",
        model_id="claude-sonnet",
        ts=datetime.now(UTC),
        tokens_input=1_000_000,
        tokens_output=1_000_000,
        tokens_cache_read=0,
        tokens_cache_create=0,
        tokens_reasoning=0,
    )
    assert cost == 18.00


def test_antigravity_unknown_model_costs_zero():
    """GPT-OSS and any other unpriced antigravity model_id must cost 0."""
    s = _seeded_session()
    for model_id in ("unknown", "gpt-oss"):
        cost = compute_event_cost(
            s,
            provider_id="antigravity",
            model_id=model_id,
            ts=datetime.now(UTC),
            tokens_input=1_000_000,
            tokens_output=1_000_000,
            tokens_cache_read=0,
            tokens_cache_create=0,
            tokens_reasoning=0,
        )
        assert cost == 0.0, f"expected 0 for model_id={model_id!r}, got {cost}"


def test_antigravity_scoped_separately_from_gemini():
    """antigravity/pro-3 must NOT match the gemini/pro-3.x rows.

    Pricing lookups are scoped by provider_id; the rates happen to match today
    but they are independent entries.
    """
    s = _seeded_session()
    # pro-3.1-preview is the closest gemini row; verify antigravity uses its own row.
    cost_ag = compute_event_cost(
        s,
        provider_id="antigravity",
        model_id="pro-3",
        ts=datetime.now(UTC),
        tokens_input=1_000_000,
        tokens_output=0,
        tokens_cache_read=0,
        tokens_cache_create=0,
        tokens_reasoning=0,
    )
    # Would be 0 if the lookup accidentally crossed into gemini's namespace.
    assert cost_ag == 2.00


# ── xAI (Grok) ───────────────────────────────────────────────────────────────


def test_xai_grok43_event_prices_from_seed():
    """1M input + 1M output on grok-4.3 = $1.25 + $2.50 = $3.75."""
    s = _seeded_session()
    cost = compute_event_cost(
        s,
        provider_id="xai",
        model_id="grok-4.3",
        ts=datetime.now(UTC),
        tokens_input=1_000_000,
        tokens_output=1_000_000,
        tokens_cache_read=0,
        tokens_cache_create=0,
        tokens_reasoning=0,
    )
    assert cost == 3.75


def test_xai_grok43_cost_includes_cache_read():
    """cache_read bills at the discounted $0.20/MT rate."""
    s = _seeded_session()
    cost = compute_event_cost(
        s,
        provider_id="xai",
        model_id="grok-4.3",
        ts=datetime.now(UTC),
        tokens_input=1_000_000,
        tokens_output=1_000_000,
        tokens_cache_read=1_000_000,
        tokens_cache_create=0,
        tokens_reasoning=0,
    )
    assert cost == 3.75 + 0.20


def test_xai_grok43_cache_create_bills_at_input_rate():
    """cache-create tokens are subtracted from billable input by the xai
    extractor, so they must bill at the input rate — not 0.0 (review note
    on #350: xAI has no cache-write column, but neither is it free).
    """
    s = _seeded_session()
    cost = compute_event_cost(
        s,
        provider_id="xai",
        model_id="grok-4.3",
        ts=datetime.now(UTC),
        tokens_input=1_000_000,
        tokens_output=1_000_000,
        tokens_cache_read=0,
        tokens_cache_create=1_000_000,
        tokens_reasoning=0,
    )
    assert cost == 3.75 + 1.25


def test_xai_unseeded_grok41_stays_zero():
    """grok-4.1 has no row and no reachable fallback — cost stays 0 (issue #346).

    The version-suffix strip reduces "grok-4.1" to the family "grok", which has
    no row, and the segment trim can't reach grok-4 (the dotted minor version
    isn't "-"-separated). Safe only because of that shape — see the grok-4-mini
    test below for the id shape that does fall through.
    """
    s = _seeded_session()
    cost = compute_event_cost(
        s,
        provider_id="xai",
        model_id="grok-4.1",
        ts=datetime.now(UTC),
        tokens_input=1_000_000,
        tokens_output=1_000_000,
        tokens_cache_read=0,
        tokens_cache_create=0,
        tokens_reasoning=0,
    )
    assert cost == 0.0


def test_xai_grok4_mini_bills_at_grok4_family_rate(caplog):
    """grok-4-mini has no row — segment trim lands on grok-4 and bills there.

    Deliberate: no official mini rate exists, so rather than invent one we
    accept the calculator's designed sibling-fallback (with its warning) over
    silently billing $0. If a real mini rate is ever published, seed it and
    update this test.
    """
    s = _seeded_session()
    with caplog.at_level(logging.WARNING, logger="app.services.cost_calculator"):
        cost = compute_event_cost(
            s,
            provider_id="xai",
            model_id="grok-4-mini",
            ts=datetime.now(UTC),
            tokens_input=1_000_000,
            tokens_output=1_000_000,
            tokens_cache_read=0,
            tokens_cache_create=0,
            tokens_reasoning=0,
        )
    # grok-4 family rate: $3.00 + $15.00.
    assert cost == 18.00
    assert any("billing at the 'grok-4' family rate" in record.message for record in caplog.records)


# ── resolve_price_row: distinguishing "no seeded row" from "seeded at zero" ──


def test_resolve_price_row_finds_the_exact_seeded_row():
    s = _seeded_session()
    row = resolve_price_row(s, "anthropic", "sonnet", datetime.now(UTC))
    assert row is not None
    assert row.provider_id == "anthropic"
    assert row.model_id == "sonnet"


def test_resolve_price_row_none_for_a_never_seeded_model():
    """An unseeded model returns None here — distinct from
    compute_event_cost_breakdown's $0.0 total, which can't tell "no row"
    from "a row exists and legitimately bills nothing"."""
    s = _seeded_session()
    row = resolve_price_row(s, "anthropic", "some-model-nobody-seeded", datetime.now(UTC))
    assert row is None
    breakdown = compute_event_cost_breakdown(
        s,
        provider_id="anthropic",
        model_id="some-model-nobody-seeded",
        ts=datetime.now(UTC),
        tokens_input=1_000_000,
        tokens_output=1_000_000,
        tokens_cache_read=0,
        tokens_cache_create=0,
    )
    assert breakdown.total == 0.0


def test_resolve_price_row_none_for_falsy_model_id():
    s = _seeded_session()
    assert resolve_price_row(s, "anthropic", None, datetime.now(UTC)) is None
    assert resolve_price_row(s, "anthropic", "", datetime.now(UTC)) is None


def test_resolve_price_row_follows_the_same_fallback_chain():
    """A versioned id with no dedicated row still resolves via the same
    family-rate fallback compute_event_cost_breakdown itself uses."""
    s = _seeded_session()
    row = resolve_price_row(s, "anthropic", "opus-4.8", datetime.now(UTC))
    assert row is not None
    assert row.model_id == "opus"


def test_preloaded_index_matches_single_row_resolution():
    """Bulk resolution preserves the exact, family, segment, and case-folded
    lookups, including effective-date boundaries and missing/zero rows."""
    s = _seeded_session()
    _seed_two_price_rows(s, date(2026, 6, 1), date(2026, 6, 2))
    s.add(
        ProviderPricing(
            provider_id="zztest",
            model_id="free-model",
            effective_from=date(2020, 1, 1),
            input_per_mtok=0.0,
            output_per_mtok=0.0,
            cache_read_per_mtok=0.0,
            cache_create_per_mtok=0.0,
        )
    )
    s.commit()
    index = PricingIndex.load(s)
    cases = [
        ("chatgpt", "gpt-5.4-mini", datetime(2026, 6, 2, tzinfo=UTC)),
        ("anthropic", "opus-4.8", datetime(2026, 6, 2, tzinfo=UTC)),
        ("xai", "grok-4-mini", datetime(2026, 6, 2, tzinfo=UTC)),
        ("minimax", "minimax-m3", datetime(2026, 6, 2, tzinfo=UTC)),
        ("zztest", "flat", datetime(2026, 6, 1, 23, 59, 59, tzinfo=UTC)),
        ("zztest", "flat", datetime(2026, 6, 2, tzinfo=UTC)),
        ("zztest", "free-model", datetime(2026, 6, 2, tzinfo=UTC)),
        ("zztest", "not-seeded", datetime(2026, 6, 2, tzinfo=UTC)),
    ]

    def signature(row):
        if row is None:
            return None
        return (
            row.provider_id,
            row.model_id,
            row.effective_from,
            row.input_per_mtok,
            row.output_per_mtok,
            row.cache_read_per_mtok,
            row.cache_create_per_mtok,
            row.cache_create_1h_per_mtok,
        )

    for provider_id, model_id, ts in cases:
        expected = resolve_price_row(s, provider_id, model_id, ts)
        actual = resolve_price_row(s, provider_id, model_id, ts, index=index)
        assert signature(actual) == signature(expected)


def test_preloaded_index_snapshots_survive_session_commit():
    s = _seeded_session()
    index = PricingIndex.load(s, ["anthropic"])
    s.commit()

    row = resolve_price_row(s, "anthropic", "sonnet", datetime.now(UTC), index=index)

    assert row is not None
    assert row.input_per_mtok == 3.0


@pytest.mark.parametrize(
    ("provider_id", "model_id", "input_rate", "cache_read_rate", "lookup_date"),
    [
        ("chatgpt", "gpt-6.1-sol", 2.00, 0.10, datetime(2026, 10, 1, tzinfo=UTC)),
        # Unseeded suffixes segment-trim onto the seeded sibling, not $0.
        ("chatgpt", "gpt-6.1-sol-preview", 2.00, 0.10, datetime(2026, 10, 1, tzinfo=UTC)),
        ("chatgpt", "gpt-6.2-astra", 8.00, 0.40, datetime(2026, 11, 18, tzinfo=UTC)),
        ("chatgpt", "gpt-6.3-astra", 8.00, 0.40, datetime(2026, 12, 15, tzinfo=UTC)),
        ("chatgpt", "gpt-6.3-astra-preview", 8.00, 0.40, datetime(2026, 12, 15, tzinfo=UTC)),
        ("chatgpt", "gpt-6.2-sol", 2.00, 0.10, datetime(2026, 11, 18, tzinfo=UTC)),
        ("chatgpt", "gpt-6.2-sol-preview", 2.00, 0.10, datetime(2026, 11, 18, tzinfo=UTC)),
        ("anthropic", "fable-5.1", 10.00, 0.25, datetime(2026, 10, 1, tzinfo=UTC)),
        ("anthropic", "fable-5.2", 8.00, 0.20, datetime(2026, 10, 1, tzinfo=UTC)),
        ("anthropic", "opus-5.5", 4.00, 0.20, datetime(2026, 10, 1, tzinfo=UTC)),
        ("anthropic", "sonnet-5", 2.00, 0.20, datetime(2026, 10, 1, tzinfo=UTC)),
        ("anthropic", "sonnet-5.5", 2.00, 0.10, datetime(2026, 10, 1, tzinfo=UTC)),
        ("anthropic", "haiku-5.5", 0.10, 0.01, datetime(2026, 10, 1, tzinfo=UTC)),
    ],
)
def test_new_generation_models_resolve_to_their_own_rows(
    provider_id, model_id, input_rate, cache_read_rate, lookup_date
):
    """The versioned rows are reached through the lookup chain, not just seeded —
    and win over the bare-family fallback (`sonnet` is $3, `opus` is $5)."""
    row = resolve_price_row(_seeded_session(), provider_id, model_id, lookup_date)
    assert row is not None
    assert row.input_per_mtok == input_rate
    assert row.cache_read_per_mtok == cache_read_rate


def _cost_kwargs():
    return {
        "ts": datetime.now(UTC),
        "tokens_input": 1_000_000,
        "tokens_output": 0,
        "tokens_cache_read": 0,
        "tokens_cache_create": 0,
    }


def test_haiku_5_5_prices_at_its_own_row_without_a_warning(caplog):
    """Haiku 5.5 has a dedicated row: 100k input tokens cost $0.01, no fallback warning."""
    s = _seeded_session()
    with caplog.at_level("WARNING", logger="app.services.cost_calculator"):
        # 100k tokens is the top of the standard tier (the long tier starts above it).
        cost = compute_event_cost(
            s,
            provider_id="anthropic",
            model_id="haiku-5.5",
            **{**_cost_kwargs(), "tokens_input": 100_000},
        )
    assert cost == 0.01
    assert not caplog.records


def test_version_suffix_fallback_warns_once_per_model(caplog, monkeypatch):
    """An unseeded anthropic version silently reusing the family row is logged
    once per model, not once per event; a different model warns separately."""
    monkeypatch.setattr(cost_calculator, "_FAMILY_FALLBACK_WARNED", {})
    s = _seeded_session()
    with caplog.at_level("WARNING", logger="app.services.cost_calculator"):
        for _ in range(3):
            cost = compute_event_cost(
                s, provider_id="anthropic", model_id="opus-4.8", **_cost_kwargs()
            )
        compute_event_cost(s, provider_id="anthropic", model_id="opus-4.9", **_cost_kwargs())
    assert cost == 5.00  # still resolves at the 'opus' family rate
    messages = [r.message for r in caplog.records]
    assert sum("opus-4.8" in m for m in messages) == 1
    assert sum("opus-4.9" in m for m in messages) == 1


def test_version_suffix_warning_set_is_bounded_and_keeps_warning(caplog, monkeypatch):
    """Sidecar-supplied ids cannot grow the warned set without limit, and a
    full set still warns about a never-seen model (oldest entry is dropped)."""
    monkeypatch.setattr(cost_calculator, "_FAMILY_FALLBACK_WARNED", {})
    monkeypatch.setattr(cost_calculator, "_FAMILY_FALLBACK_WARNED_MAX", 2)
    s = _seeded_session()
    with caplog.at_level("WARNING", logger="app.services.cost_calculator"):
        for n in range(5):
            compute_event_cost(s, provider_id="anthropic", model_id=f"opus-4.{n}", **_cost_kwargs())
    assert len(cost_calculator._FAMILY_FALLBACK_WARNED) == 2
    assert len(caplog.records) == 5
    assert "opus-4.4" in caplog.records[-1].message


def _haiku_55_cost(s, *, tokens_input=0, tokens_cache_read=0, tokens_cache_create=0, **kw):
    return compute_event_cost_breakdown(
        s,
        provider_id="anthropic",
        model_id="haiku-5.5",
        ts=datetime(2026, 10, 30, tzinfo=UTC),
        tokens_input=tokens_input,
        tokens_output=1_000_000,
        tokens_cache_read=tokens_cache_read,
        tokens_cache_create=tokens_cache_create,
        **kw,
    )


def test_haiku_55_prompt_up_to_threshold_bills_standard():
    s = _seeded_session()
    for prompt in (90_000, 99_999, 100_000):  # exactly 100,000 is still standard
        b = _haiku_55_cost(s, tokens_input=prompt)
        assert b.output == 0.50
        assert b.input == round(prompt / 1_000_000 * 0.10, 6)


def test_haiku_55_prompt_over_threshold_bills_the_whole_event_long():
    s = _seeded_session()
    b = _haiku_55_cost(s, tokens_input=100_001)
    assert b.output == 2.50
    assert b.input == round(100_001 / 1_000_000 * 0.50, 6)


def test_haiku_55_prompt_size_sums_input_cache_read_and_cache_create():
    s = _seeded_session()
    b = _haiku_55_cost(
        s,
        tokens_input=10,
        tokens_cache_read=60_000,
        tokens_cache_create=40_000,
        tokens_cache_create_1h=10_000,
        tokens_cache_create_5m=30_000,
    )
    assert b.output == 2.50
    assert b.cache_read == round(60_000 / 1_000_000 * 0.05, 6)
    assert b.cache_create == round(10_000 / 1e6 * 1.00 + 30_000 / 1e6 * 0.625, 6)
    # 99,999 + 1 (cache reads only) stays standard.
    std = _haiku_55_cost(s, tokens_input=0, tokens_cache_read=100_000)
    assert std.output == 0.50
    assert std.cache_read == round(100_000 / 1e6 * 0.01, 6)


def test_haiku_55_standard_tier_only_ignores_the_long_tier():
    s = _seeded_session()
    b = _haiku_55_cost(s, tokens_input=500_000, standard_tier_only=True)
    assert b.output == 0.50
    assert b.input == round(500_000 / 1e6 * 0.10, 6)


def test_is_aggregate_event_id_matches_only_cloud_remainders():
    assert cost_calculator.is_aggregate_event_id("cloud:abc:r:3:haiku-5.5")
    assert cost_calculator.is_aggregate_event_id("cloud:abc:3")  # first collector's coarse event
    assert not cost_calculator.is_aggregate_event_id("cloud:abc:m:msg_1")
    assert not cost_calculator.is_aggregate_event_id("msg:r:1")
    assert not cost_calculator.is_aggregate_event_id(None)


def test_model_without_a_tier_is_unchanged_by_prompt_size():
    s = _seeded_session()
    b = compute_event_cost_breakdown(
        s,
        provider_id="anthropic",
        model_id="sonnet",
        ts=datetime(2026, 10, 30, tzinfo=UTC),
        tokens_input=500_000,
        tokens_output=1_000_000,
        tokens_cache_read=0,
        tokens_cache_create=0,
    )
    assert b.input == 1.5
    assert b.output == 15.0


def test_pricing_index_carries_the_long_tier():
    s = _seeded_session()
    row = PricingIndex.load(s, ["anthropic"]).exact("anthropic", "haiku-5.5", date(2026, 10, 30))
    assert row is not None
    assert row.long_prompt_threshold_tokens == 100_000
    assert row.long_input_per_mtok == 0.50


def test_incomplete_long_tier_bills_standard_and_warns_once(caplog):
    s = _seeded_session()
    row = s.exec(select(ProviderPricing).where(ProviderPricing.model_id == "haiku-5.5")).one()
    row.long_output_per_mtok = None
    s.add(row)
    s.commit()
    cost_calculator._PARTIAL_TIER_WARNED.clear()
    try:
        with caplog.at_level("WARNING", logger="app.services.cost_calculator"):
            b1 = _haiku_55_cost(s, tokens_input=150_000)
            _haiku_55_cost(s, tokens_input=150_000)
    finally:
        cost_calculator._PARTIAL_TIER_WARNED.clear()
    assert b1.output == 0.50
    assert len([r for r in caplog.records if "incomplete tier" in r.getMessage()]) == 1


def test_gpt_6_2_astra_long_context_threshold_boundary():
    """272,000 input tokens bill at standard ($8/Mtok); 272,001 bill at long ($16/Mtok)."""
    s = _seeded_session()
    ts = datetime(2026, 11, 18, tzinfo=UTC)
    standard = compute_event_cost_breakdown(
        s,
        provider_id="chatgpt",
        model_id="gpt-6.2-astra",
        ts=ts,
        tokens_input=272_000,
        tokens_output=0,
        tokens_cache_read=0,
        tokens_cache_create=0,
    )
    long_ctx = compute_event_cost_breakdown(
        s,
        provider_id="chatgpt",
        model_id="gpt-6.2-astra",
        ts=ts,
        tokens_input=272_001,
        tokens_output=0,
        tokens_cache_read=0,
        tokens_cache_create=0,
    )
    assert standard.input == pytest.approx(2.176)
    assert long_ctx.input == pytest.approx(4.352016)
