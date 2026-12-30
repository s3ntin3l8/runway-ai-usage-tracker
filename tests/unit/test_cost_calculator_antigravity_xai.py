"""Unit tests for antigravity and xAI cost resolution."""

import logging
from datetime import UTC, datetime

from app.services.cost_calculator import compute_event_cost
from tests.unit._cost_calculator_helpers import _seeded_session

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
    """1M prompt tokens bill at the >=200k long tier: $2.50 + $5.00 = $7.50."""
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
    assert cost == 7.50


def test_xai_grok43_cost_includes_cache_read():
    """cache_read bills at the long-tier discounted $0.40/MT rate."""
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
    assert cost == 7.50 + 0.40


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
    assert cost == 7.50 + 2.50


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
