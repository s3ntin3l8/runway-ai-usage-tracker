from datetime import date

import pytest
from sqlmodel import Session, SQLModel, create_engine, select
from sqlmodel.pool import StaticPool

from app.models.db import ProviderPricing
from app.services.pricing_seed import PRICING_SEED, seed_pricing_table


def _make_session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    return Session(engine)


def test_seed_inserts_all_rows_on_empty_db():
    s = _make_session()
    seed_pricing_table(s)
    rows = s.exec(select(ProviderPricing)).all()
    assert len(rows) == len(PRICING_SEED)


def test_seed_is_idempotent():
    s = _make_session()
    seed_pricing_table(s)
    seed_pricing_table(s)  # second call should be a no-op
    rows = s.exec(select(ProviderPricing)).all()
    assert len(rows) == len(PRICING_SEED)


def test_seed_chatgpt_gpt54_mini_rates():
    s = _make_session()
    seed_pricing_table(s)
    row = s.exec(
        select(ProviderPricing).where(
            ProviderPricing.provider_id == "chatgpt",
            ProviderPricing.model_id == "gpt-5.4-mini",
        )
    ).first()
    assert row is not None
    assert row.input_per_mtok == 0.75
    assert row.output_per_mtok == 4.50
    assert row.cache_read_per_mtok == 0.075
    assert row.cache_create_per_mtok == 0.0


def test_seed_chatgpt_gpt6_sol_rates():
    """Per developers.openai.com/api/docs/pricing (checked 2026-09-27).

    Cache-write is published for this generation at 1.25x input (issue #369).
    """
    s = _make_session()
    seed_pricing_table(s)
    row = s.exec(
        select(ProviderPricing).where(
            ProviderPricing.provider_id == "chatgpt",
            ProviderPricing.model_id == "gpt-6-sol",
        )
    ).first()
    assert row is not None
    assert row.input_per_mtok == 2.00
    assert row.output_per_mtok == 10.00
    assert row.cache_read_per_mtok == 0.20
    assert row.cache_create_per_mtok == 2.50


def test_seed_chatgpt_gpt6_luna_rates():
    """Per developers.openai.com/api/docs/pricing (checked 2026-09-27).

    Cache-write is published for this generation at 1.25x input (issue #369).
    """
    s = _make_session()
    seed_pricing_table(s)
    row = s.exec(
        select(ProviderPricing).where(
            ProviderPricing.provider_id == "chatgpt",
            ProviderPricing.model_id == "gpt-6-luna",
        )
    ).first()
    assert row is not None
    assert row.input_per_mtok == 0.10
    assert row.output_per_mtok == 0.50
    assert row.cache_read_per_mtok == 0.01
    assert row.cache_create_per_mtok == 0.125


def test_seed_chatgpt_gpt6_astra_rates():
    """Per developers.openai.com/api/docs/pricing (checked 2026-09-27).

    Cache-write is published for this generation at 1.25x input (issue #369).
    """
    s = _make_session()
    seed_pricing_table(s)
    row = s.exec(
        select(ProviderPricing).where(
            ProviderPricing.provider_id == "chatgpt",
            ProviderPricing.model_id == "gpt-6-astra",
        )
    ).first()
    assert row is not None
    assert row.input_per_mtok == 10.00
    assert row.output_per_mtok == 50.00
    assert row.cache_read_per_mtok == 1.00
    assert row.cache_create_per_mtok == 12.50


def test_seed_chatgpt_gpt56_terra_and_luna_cache_write_rates():
    """gpt-5.6-terra / gpt-5.6-luna cache-write at 1.25x input (issue #369)."""
    s = _make_session()
    seed_pricing_table(s)
    terra = s.exec(
        select(ProviderPricing).where(
            ProviderPricing.provider_id == "chatgpt",
            ProviderPricing.model_id == "gpt-5.6-terra",
        )
    ).first()
    assert terra is not None
    assert terra.cache_create_per_mtok == 2.50

    luna = s.exec(
        select(ProviderPricing).where(
            ProviderPricing.provider_id == "chatgpt",
            ProviderPricing.model_id == "gpt-5.6-luna",
        )
    ).first()
    assert luna is not None
    assert luna.cache_create_per_mtok == 0.25


def test_seed_chatgpt_bare_gpt56_inherits_sol_rate():
    """Bare gpt-5.6 (pre-codename-preservation events) prices at the
    generation's standard (sol) tier rather than falling to $0."""
    s = _make_session()
    seed_pricing_table(s)
    row = s.exec(
        select(ProviderPricing).where(
            ProviderPricing.provider_id == "chatgpt",
            ProviderPricing.model_id == "gpt-5.6",
        )
    ).first()
    assert row is not None
    assert row.input_per_mtok == 4.00
    assert row.output_per_mtok == 20.00
    assert row.cache_read_per_mtok == 0.40
    assert row.cache_create_per_mtok == 5.00  # 1.25x input, inherited from gpt-5.6-sol (#369)


def test_seed_chatgpt_gpt56_sol_cache_write_rate():
    """gpt-5.6-sol cache-write at 1.25x input (issue #369)."""
    s = _make_session()
    seed_pricing_table(s)
    row = s.exec(
        select(ProviderPricing).where(
            ProviderPricing.provider_id == "chatgpt",
            ProviderPricing.model_id == "gpt-5.6-sol",
        )
    ).first()
    assert row is not None
    assert row.cache_create_per_mtok == 5.00


def test_seed_chatgpt_older_rows_stay_at_zero_cache_create():
    """Older chatgpt generations (pre gpt-5.6/gpt-6) have no published
    cache-write rate — cache_create_per_mtok must stay 0.0 (issue #369)."""
    s = _make_session()
    seed_pricing_table(s)
    for model_id in ("gpt-5", "codex", "gpt-5.5", "gpt-5.4", "gpt-5.3-codex", "gpt-5-mini"):
        row = s.exec(
            select(ProviderPricing).where(
                ProviderPricing.provider_id == "chatgpt",
                ProviderPricing.model_id == model_id,
            )
        ).first()
        assert row is not None, f"expected a seeded row for {model_id}"
        assert row.cache_create_per_mtok == 0.0, f"{model_id} should stay unpriced for cache writes"


def test_seed_backfills_cache_create_per_mtok_on_existing_row():
    """A row already committed to the DB with cache_create_per_mtok=0.0
    (simulating a pre-#369 deployment) gets backfilled in place on re-seed,
    the same way cache_create_1h_per_mtok is backfilled."""
    s = _make_session()
    s.add(
        ProviderPricing(
            provider_id="chatgpt",
            model_id="gpt-6-sol",
            effective_from=date.fromisoformat("2026-09-01"),
            input_per_mtok=2.00,
            output_per_mtok=10.00,
            cache_read_per_mtok=0.20,
            cache_create_per_mtok=0.0,
            cache_create_1h_per_mtok=0.0,
            notes="pre-#369 seed",
        )
    )
    s.commit()

    seed_pricing_table(s)

    row = s.exec(
        select(ProviderPricing).where(
            ProviderPricing.provider_id == "chatgpt",
            ProviderPricing.model_id == "gpt-6-sol",
        )
    ).first()
    assert row is not None
    assert row.cache_create_per_mtok == 2.50
    # No second row was versioned in — the backfill updates in place.
    rows = s.exec(
        select(ProviderPricing).where(
            ProviderPricing.provider_id == "chatgpt",
            ProviderPricing.model_id == "gpt-6-sol",
        )
    ).all()
    assert len(rows) == 1


def test_seed_does_not_clobber_user_hand_tuned_cache_create_rate():
    """A row a user already hand-set to a non-zero cache_create_per_mtok must
    not be overwritten by the seed's rate on re-seed."""
    s = _make_session()
    s.add(
        ProviderPricing(
            provider_id="chatgpt",
            model_id="gpt-6-sol",
            effective_from=date.fromisoformat("2026-09-01"),
            input_per_mtok=2.00,
            output_per_mtok=10.00,
            cache_read_per_mtok=0.20,
            cache_create_per_mtok=9.99,  # user hand-tuned this
            cache_create_1h_per_mtok=0.0,
            notes="user-tuned",
        )
    )
    s.commit()

    seed_pricing_table(s)

    row = s.exec(
        select(ProviderPricing).where(
            ProviderPricing.provider_id == "chatgpt",
            ProviderPricing.model_id == "gpt-6-sol",
        )
    ).first()
    assert row is not None
    assert row.cache_create_per_mtok == 9.99


def test_seed_preserves_anthropic_sonnet_rates():
    s = _make_session()
    seed_pricing_table(s)
    sonnet = s.exec(
        select(ProviderPricing).where(
            ProviderPricing.provider_id == "anthropic",
            ProviderPricing.model_id == "sonnet",
        )
    ).first()
    assert sonnet is not None
    assert sonnet.input_per_mtok == 3.00
    assert sonnet.output_per_mtok == 15.00
    assert sonnet.cache_read_per_mtok == 0.30
    assert sonnet.cache_create_per_mtok == 3.75


def test_seed_anthropic_fable_rates():
    """Per https://platform.claude.com/docs/en/about-claude/pricing (Fable 5)."""
    s = _make_session()
    seed_pricing_table(s)
    fable = s.exec(
        select(ProviderPricing).where(
            ProviderPricing.provider_id == "anthropic",
            ProviderPricing.model_id == "fable",
        )
    ).first()
    assert fable is not None
    assert fable.input_per_mtok == 10.00
    assert fable.output_per_mtok == 50.00
    assert fable.cache_read_per_mtok == 1.00
    assert fable.cache_create_per_mtok == 12.50


def _anthropic_row(model_id: str) -> ProviderPricing:
    s = _make_session()
    seed_pricing_table(s)
    row = s.exec(
        select(ProviderPricing).where(
            ProviderPricing.provider_id == "anthropic",
            ProviderPricing.model_id == model_id,
        )
    ).first()
    assert row is not None
    return row


def test_seed_anthropic_fable_5_1_cache_read_is_discounted():
    """Fable 5.1 cache hits are 0.025x input ($0.25), unlike Fable 5's $1.00."""
    row = _anthropic_row("fable-5.1")
    assert row.input_per_mtok == 10.00
    assert row.output_per_mtok == 50.00
    assert row.cache_read_per_mtok == 0.25
    assert row.cache_create_per_mtok == 12.50
    assert row.cache_create_1h_per_mtok == 20.00


def test_seed_anthropic_fable_5_2_rates():
    """Fable 5.2 is $8/$40, below Fable 5.1's $10/$50; cache hits 0.025x input."""
    row = _anthropic_row("fable-5.2")
    assert row.input_per_mtok == 8.00
    assert row.output_per_mtok == 40.00
    assert row.cache_read_per_mtok == 0.20
    assert row.cache_create_per_mtok == 10.00
    assert row.cache_create_1h_per_mtok == 16.00


def test_seed_anthropic_opus_5_5_rates():
    """Opus 5.5 is $4/$20, not the bare `opus` family's $5/$25."""
    row = _anthropic_row("opus-5.5")
    assert row.input_per_mtok == 4.00
    assert row.output_per_mtok == 20.00
    assert row.cache_read_per_mtok == 0.20
    assert row.cache_create_per_mtok == 5.00
    assert row.cache_create_1h_per_mtok == 8.00


def test_seed_anthropic_sonnet_5_rates():
    """Sonnet 5 is $2/$10 — not the bare `sonnet` (4.5) family's $3/$15."""
    row = _anthropic_row("sonnet-5")
    assert row.input_per_mtok == 2.00
    assert row.output_per_mtok == 10.00
    assert row.cache_read_per_mtok == 0.20
    assert row.cache_create_per_mtok == 2.50
    assert row.cache_create_1h_per_mtok == 4.00


def test_seed_anthropic_sonnet_5_5_cache_read_is_discounted():
    """Sonnet 5.5 cache hits are 0.05x input ($0.10), unlike Sonnet 5's $0.20."""
    row = _anthropic_row("sonnet-5.5")
    assert row.input_per_mtok == 2.00
    assert row.output_per_mtok == 10.00
    assert row.cache_read_per_mtok == 0.10
    assert row.cache_create_per_mtok == 2.50
    assert row.cache_create_1h_per_mtok == 4.00


def test_seed_anthropic_haiku_5_5_rates():
    """Haiku 5.5 (prompts up to 100k tokens) is $0.10/$0.50, not Haiku 4.5's $1/$5."""
    row = _anthropic_row("haiku-5.5")
    assert row.input_per_mtok == 0.10
    assert row.output_per_mtok == 0.50
    assert row.cache_read_per_mtok == 0.01
    assert row.cache_create_per_mtok == 0.125
    assert row.cache_create_1h_per_mtok == 0.20


def _sonnet_55_cache_read(s) -> float:
    return (
        s.exec(
            select(ProviderPricing).where(
                ProviderPricing.provider_id == "anthropic",
                ProviderPricing.model_id == "sonnet-5.5",
            )
        )
        .one()
        .cache_read_per_mtok
    )


def test_seed_corrects_sonnet_5_5_cache_read_on_an_existing_db():
    """A DB seeded with the old 0.20 rate is fixed in place on the next seed."""
    s = _make_session()
    seed_pricing_table(s)
    row = s.exec(
        select(ProviderPricing).where(
            ProviderPricing.provider_id == "anthropic",
            ProviderPricing.model_id == "sonnet-5.5",
        )
    ).one()
    row.cache_read_per_mtok = 0.20
    s.add(row)
    s.commit()
    seed_pricing_table(s)
    s.expire_all()
    assert _sonnet_55_cache_read(s) == 0.10
    # Sonnet 5 legitimately shares the 0.20 value and must be untouched.
    sonnet_5 = s.exec(
        select(ProviderPricing).where(
            ProviderPricing.provider_id == "anthropic",
            ProviderPricing.model_id == "sonnet-5",
        )
    ).one()
    assert sonnet_5.cache_read_per_mtok == 0.20


def test_seed_keeps_a_hand_tuned_sonnet_5_5_cache_read():
    """The correction only touches the old wrong value, never a tuned one."""
    s = _make_session()
    seed_pricing_table(s)
    row = s.exec(
        select(ProviderPricing).where(
            ProviderPricing.provider_id == "anthropic",
            ProviderPricing.model_id == "sonnet-5.5",
        )
    ).one()
    row.cache_read_per_mtok = 0.15
    s.add(row)
    s.commit()
    seed_pricing_table(s)
    s.expire_all()
    assert _sonnet_55_cache_read(s) == 0.15


def test_seed_chatgpt_gpt6_2_sol_and_astra_rates():
    """Per developers.openai.com/api/docs/pricing (checked 2026-11-18)."""
    s = _make_session()
    seed_pricing_table(s)

    astra = s.exec(
        select(ProviderPricing).where(
            ProviderPricing.provider_id == "chatgpt",
            ProviderPricing.model_id == "gpt-6.2-astra",
        )
    ).first()
    assert astra is not None
    assert astra.input_per_mtok == 8.00
    assert astra.output_per_mtok == 40.00
    assert astra.cache_read_per_mtok == 0.40
    assert astra.cache_create_per_mtok == 10.00
    assert astra.long_prompt_threshold_tokens == 272_000
    assert astra.long_input_per_mtok == 16.00
    assert astra.long_output_per_mtok == 60.00
    assert astra.long_cache_read_per_mtok == 0.80
    assert astra.long_cache_create_per_mtok == 20.00

    sol = s.exec(
        select(ProviderPricing).where(
            ProviderPricing.provider_id == "chatgpt",
            ProviderPricing.model_id == "gpt-6.2-sol",
        )
    ).first()
    assert sol is not None
    assert sol.input_per_mtok == 2.00
    assert sol.output_per_mtok == 10.00
    assert sol.cache_read_per_mtok == 0.10
    assert sol.cache_create_per_mtok == 2.50
    assert sol.long_prompt_threshold_tokens == 272_000
    assert sol.long_input_per_mtok == 4.00
    assert sol.long_output_per_mtok == 15.00
    assert sol.long_cache_read_per_mtok == 0.20
    assert sol.long_cache_create_per_mtok == 5.00


def test_seed_chatgpt_gpt6_3_astra_rates():
    """Per developers.openai.com/api/docs/pricing (checked 2026-12-15)."""
    s = _make_session()
    seed_pricing_table(s)
    astra = s.exec(
        select(ProviderPricing).where(
            ProviderPricing.provider_id == "chatgpt",
            ProviderPricing.model_id == "gpt-6.3-astra",
        )
    ).first()
    assert astra is not None
    assert astra.effective_from == date(2026, 12, 1)
    assert astra.cache_create_1h_per_mtok == 0.0
    assert astra.long_cache_create_1h_per_mtok is None
    assert astra.input_per_mtok == 8.00
    assert astra.output_per_mtok == 40.00
    assert astra.cache_read_per_mtok == 0.40
    assert astra.cache_create_per_mtok == 10.00
    assert astra.long_prompt_threshold_tokens == 272_000
    assert astra.long_input_per_mtok == 16.00
    assert astra.long_output_per_mtok == 60.00
    assert astra.long_cache_read_per_mtok == 0.80
    assert astra.long_cache_create_per_mtok == 20.00


def test_seed_chatgpt_gpt6_1_sol_rates():
    """GPT-6.1 Sol matches gpt-6-sol except cached input ($0.10 vs $0.20)."""
    s = _make_session()
    seed_pricing_table(s)
    row = s.exec(
        select(ProviderPricing).where(
            ProviderPricing.provider_id == "chatgpt",
            ProviderPricing.model_id == "gpt-6.1-sol",
        )
    ).first()
    assert row is not None
    assert row.input_per_mtok == 2.00
    assert row.output_per_mtok == 10.00
    assert row.cache_read_per_mtok == 0.10
    assert row.cache_create_per_mtok == 2.50


def test_seed_gemini_2_5_pro_rates_match_official():
    """Per https://ai.google.dev/gemini-api/docs/pricing (paid tier, ≤200K)."""
    s = _make_session()
    seed_pricing_table(s)
    pro = s.exec(
        select(ProviderPricing).where(
            ProviderPricing.provider_id == "gemini",
            ProviderPricing.model_id == "pro-2.5",
        )
    ).first()
    assert pro is not None
    assert pro.input_per_mtok == 1.25
    assert pro.output_per_mtok == 10.00
    assert pro.cache_read_per_mtok == 0.125
    assert pro.cache_create_per_mtok == 0.0


def test_seed_gemini_2_5_flash_rates_match_official():
    s = _make_session()
    seed_pricing_table(s)
    flash = s.exec(
        select(ProviderPricing).where(
            ProviderPricing.provider_id == "gemini",
            ProviderPricing.model_id == "flash-2.5",
        )
    ).first()
    assert flash is not None
    assert flash.input_per_mtok == 0.30
    assert flash.output_per_mtok == 2.50
    assert flash.cache_read_per_mtok == 0.03
    assert flash.cache_create_per_mtok == 0.0


def test_seed_gemini_2_5_flash_lite_rates_match_official():
    s = _make_session()
    seed_pricing_table(s)
    flash_lite = s.exec(
        select(ProviderPricing).where(
            ProviderPricing.provider_id == "gemini",
            ProviderPricing.model_id == "flash-lite-2.5",
        )
    ).first()
    assert flash_lite is not None
    assert flash_lite.input_per_mtok == 0.10
    assert flash_lite.output_per_mtok == 0.40
    assert flash_lite.cache_read_per_mtok == 0.01
    assert flash_lite.cache_create_per_mtok == 0.0


def test_seed_gemini_3_1_pro_preview_rates_match_official():
    """Per https://ai.google.dev/gemini-api/docs/pricing (paid tier, ≤200K)."""
    s = _make_session()
    seed_pricing_table(s)
    pro = s.exec(
        select(ProviderPricing).where(
            ProviderPricing.provider_id == "gemini",
            ProviderPricing.model_id == "pro-3.1-preview",
        )
    ).first()
    assert pro is not None
    assert pro.input_per_mtok == 2.00
    assert pro.output_per_mtok == 12.00
    assert pro.cache_read_per_mtok == 0.20
    assert pro.cache_create_per_mtok == 0.0


# ── Antigravity pricing rows ──────────────────────────────────────────────────


def test_seed_antigravity_pro3_rates():
    """Antigravity Gemini 3.x Pro mirrors the standard-tier gemini pro-3.1-preview rate."""
    s = _make_session()
    seed_pricing_table(s)
    row = s.exec(
        select(ProviderPricing).where(
            ProviderPricing.provider_id == "antigravity",
            ProviderPricing.model_id == "pro-3",
        )
    ).first()
    assert row is not None
    assert row.input_per_mtok == 2.00
    assert row.output_per_mtok == 12.00
    assert row.cache_read_per_mtok == 0.20
    assert row.cache_create_per_mtok == 0.0


def test_seed_antigravity_flash3_rates():
    """Antigravity Gemini 3.x Flash mirrors the standard-tier gemini flash-3-preview rate."""
    s = _make_session()
    seed_pricing_table(s)
    row = s.exec(
        select(ProviderPricing).where(
            ProviderPricing.provider_id == "antigravity",
            ProviderPricing.model_id == "flash-3",
        )
    ).first()
    assert row is not None
    assert row.input_per_mtok == 0.50
    assert row.output_per_mtok == 3.00
    assert row.cache_read_per_mtok == 0.05
    assert row.cache_create_per_mtok == 0.0


def test_seed_antigravity_flash_lite3_rates():
    s = _make_session()
    seed_pricing_table(s)
    row = s.exec(
        select(ProviderPricing).where(
            ProviderPricing.provider_id == "antigravity",
            ProviderPricing.model_id == "flash-lite-3",
        )
    ).first()
    assert row is not None
    assert row.input_per_mtok == 0.25
    assert row.output_per_mtok == 1.50
    assert row.cache_read_per_mtok == 0.025
    assert row.cache_create_per_mtok == 0.0


def test_seed_antigravity_flash_35_rates():
    """Per https://ai.google.dev/gemini-api/docs/pricing (paid tier)."""
    s = _make_session()
    seed_pricing_table(s)
    row = s.exec(
        select(ProviderPricing).where(
            ProviderPricing.provider_id == "antigravity",
            ProviderPricing.model_id == "flash-3.5",
        )
    ).first()
    assert row is not None
    assert row.input_per_mtok == 1.50
    assert row.output_per_mtok == 9.00
    assert row.cache_read_per_mtok == 0.15
    assert row.cache_create_per_mtok == 0.0


def test_seed_antigravity_flash_36_rates():
    s = _make_session()
    seed_pricing_table(s)
    row = s.exec(
        select(ProviderPricing).where(
            ProviderPricing.provider_id == "antigravity",
            ProviderPricing.model_id == "flash-3.6",
        )
    ).first()
    assert row is not None
    assert row.input_per_mtok == 1.50
    assert row.output_per_mtok == 7.50
    assert row.cache_read_per_mtok == 0.15
    assert row.cache_create_per_mtok == 0.0


def test_seed_antigravity_flash_37_rates():
    s = _make_session()
    seed_pricing_table(s)
    row = s.exec(
        select(ProviderPricing).where(
            ProviderPricing.provider_id == "antigravity",
            ProviderPricing.model_id == "flash-3.7",
        )
    ).first()
    assert row is not None
    assert row.input_per_mtok == 0.75
    assert row.output_per_mtok == 3.75
    assert row.cache_read_per_mtok == 0.075
    assert row.cache_create_per_mtok == 0.0


def test_seed_antigravity_flash_38_rates():
    s = _make_session()
    seed_pricing_table(s)
    row = s.exec(
        select(ProviderPricing).where(
            ProviderPricing.provider_id == "antigravity",
            ProviderPricing.model_id == "flash-3.8",
        )
    ).first()
    assert row is not None
    assert row.input_per_mtok == 0.75
    assert row.output_per_mtok == 3.75
    assert row.cache_read_per_mtok == 0.075
    assert row.cache_create_per_mtok == 0.0


def test_seed_antigravity_pro_31_rates():
    s = _make_session()
    seed_pricing_table(s)
    row = s.exec(
        select(ProviderPricing).where(
            ProviderPricing.provider_id == "antigravity",
            ProviderPricing.model_id == "pro-3.1",
        )
    ).first()
    assert row is not None
    assert row.input_per_mtok == 2.00
    assert row.output_per_mtok == 12.00
    assert row.cache_read_per_mtok == 0.20
    assert row.cache_create_per_mtok == 0.0


def test_seed_antigravity_bare_pro_rates():
    """Bare pro (no version) uses Gemini's lower 2.5-pro-equivalent rate."""
    s = _make_session()
    seed_pricing_table(s)
    row = s.exec(
        select(ProviderPricing).where(
            ProviderPricing.provider_id == "antigravity",
            ProviderPricing.model_id == "pro",
        )
    ).first()
    assert row is not None
    assert row.input_per_mtok == 1.25
    assert row.output_per_mtok == 10.00
    assert row.cache_read_per_mtok == 0.125
    assert row.cache_create_per_mtok == 0.0


def test_seed_antigravity_bare_flash_rates():
    s = _make_session()
    seed_pricing_table(s)
    row = s.exec(
        select(ProviderPricing).where(
            ProviderPricing.provider_id == "antigravity",
            ProviderPricing.model_id == "flash",
        )
    ).first()
    assert row is not None
    assert row.input_per_mtok == 0.30
    assert row.output_per_mtok == 2.50
    assert row.cache_read_per_mtok == 0.03
    assert row.cache_create_per_mtok == 0.0


def test_seed_antigravity_bare_flash_lite_rates():
    s = _make_session()
    seed_pricing_table(s)
    row = s.exec(
        select(ProviderPricing).where(
            ProviderPricing.provider_id == "antigravity",
            ProviderPricing.model_id == "flash-lite",
        )
    ).first()
    assert row is not None
    assert row.input_per_mtok == 0.10
    assert row.output_per_mtok == 0.40
    assert row.cache_read_per_mtok == 0.01
    assert row.cache_create_per_mtok == 0.0


def test_seed_antigravity_gemini_default_rates():
    """gemini-default with no family in display bills at Gemini 3.5 Flash rates."""
    s = _make_session()
    seed_pricing_table(s)
    row = s.exec(
        select(ProviderPricing).where(
            ProviderPricing.provider_id == "antigravity",
            ProviderPricing.model_id == "gemini-default",
        )
    ).first()
    assert row is not None
    assert row.input_per_mtok == 1.50
    assert row.output_per_mtok == 9.00
    assert row.cache_read_per_mtok == 0.15
    assert row.cache_create_per_mtok == 0.0


def test_seed_antigravity_claude_opus_rates():
    """Antigravity Claude Opus uses official Claude Opus 4.x pricing."""
    s = _make_session()
    seed_pricing_table(s)
    row = s.exec(
        select(ProviderPricing).where(
            ProviderPricing.provider_id == "antigravity",
            ProviderPricing.model_id == "claude-opus",
        )
    ).first()
    assert row is not None
    assert row.input_per_mtok == 5.00
    assert row.output_per_mtok == 25.00
    assert row.cache_read_per_mtok == 0.50
    assert row.cache_create_per_mtok == 6.25


def test_seed_antigravity_claude_sonnet_rates():
    """Antigravity Claude Sonnet uses official Claude Sonnet 4.x pricing."""
    s = _make_session()
    seed_pricing_table(s)
    row = s.exec(
        select(ProviderPricing).where(
            ProviderPricing.provider_id == "antigravity",
            ProviderPricing.model_id == "claude-sonnet",
        )
    ).first()
    assert row is not None
    assert row.input_per_mtok == 3.00
    assert row.output_per_mtok == 15.00
    assert row.cache_read_per_mtok == 0.30
    assert row.cache_create_per_mtok == 3.75


def test_seed_antigravity_no_gpt_oss_row():
    """GPT-OSS 120B is intentionally unpriced — no row means cost defaults to 0."""
    s = _make_session()
    seed_pricing_table(s)
    row = s.exec(
        select(ProviderPricing).where(
            ProviderPricing.provider_id == "antigravity",
            ProviderPricing.model_id == "gpt-oss",
        )
    ).first()
    assert row is None


# ── xAI (Grok) pricing rows ──────────────────────────────────────────────────


def test_seed_xai_grok43_rates():
    """Per https://docs.x.ai/developers/pricing (<200k prompt tier)."""
    s = _make_session()
    seed_pricing_table(s)
    row = s.exec(
        select(ProviderPricing).where(
            ProviderPricing.provider_id == "xai",
            ProviderPricing.model_id == "grok-4.3",
        )
    ).first()
    assert row is not None
    assert row.input_per_mtok == 1.25
    assert row.output_per_mtok == 2.50
    assert row.cache_read_per_mtok == 0.20
    assert row.cache_create_per_mtok == 1.25  # no write premium: bills as input
    assert row.effective_from.isoformat() == "2025-07-01"


def test_seed_xai_grok_build_rates():
    """Observed grok CLI signals.json id inherits grok-build-0.1 rates."""
    s = _make_session()
    seed_pricing_table(s)
    row = s.exec(
        select(ProviderPricing).where(
            ProviderPricing.provider_id == "xai",
            ProviderPricing.model_id == "grok-build",
        )
    ).first()
    assert row is not None
    assert row.input_per_mtok == 1.00
    assert row.output_per_mtok == 2.00
    assert row.cache_read_per_mtok == 0.20
    assert row.cache_create_per_mtok == 1.00


def test_seed_xai_unpriced_ids_have_no_row():
    """grok-4.1 / grok-4-mini get no dedicated row (issue #346).

    This only pins the seed contents — the calculator-level consequence of
    having no row differs per id (grok-4.1 stays $0, grok-4-mini falls back to
    the grok-4 family rate) and is pinned in test_cost_calculator_antigravity_xai.py.
    """
    s = _make_session()
    seed_pricing_table(s)
    for model_id in ("grok-4.1", "grok-4-mini"):
        row = s.exec(
            select(ProviderPricing).where(
                ProviderPricing.provider_id == "xai",
                ProviderPricing.model_id == model_id,
            )
        ).first()
        assert row is None, f"{model_id} should have no pricing row"


def _row(s, provider_id, model_id, on):
    from datetime import datetime

    from app.services.cost_calculator import resolve_price_row

    return resolve_price_row(s, provider_id, model_id, datetime.combine(on, datetime.min.time()))


def test_seed_opencode_deepseek_rates():
    s = _make_session()
    seed_pricing_table(s)
    for model_id, inp, out, cache in (
        ("deepseek-v4.1-flash", 0.30, 1.20, 0.006),
        ("deepseek-v4-flash", 0.30, 1.20, 0.006),
        ("deepseek-v4-pro", 1.74, 3.48, 0.145),
    ):
        row = _row(s, "opencode", model_id, date(2026, 9, 1))
        assert row is not None, model_id
        assert (row.input_per_mtok, row.output_per_mtok, row.cache_read_per_mtok) == (
            inp,
            out,
            cache,
        )


def test_seed_opencode_deepseek_does_not_shadow_byok_deepseek_rows():
    s = _make_session()
    seed_pricing_table(s)
    byok = _row(s, "deepseek", "deepseek-v4-pro", date(2026, 9, 1))
    assert byok is not None and byok.input_per_mtok == 0.66


def test_seed_gemini_4_argon_promo_then_list_price():
    s = _make_session()
    seed_pricing_table(s)
    for provider in ("gemini", "antigravity"):
        promo = _row(s, provider, "gemini-4-argon", date(2026, 11, 30))
        assert promo is not None
        assert (promo.input_per_mtok, promo.output_per_mtok, promo.cache_read_per_mtok) == (
            2.00,
            10.00,
            0.10,
        )
        listed = _row(s, provider, "gemini-4-argon", date(2026, 12, 1))
        assert listed is not None
        assert (listed.input_per_mtok, listed.output_per_mtok, listed.cache_read_per_mtok) == (
            4.00,
            20.00,
            0.20,
        )


def test_seed_gemini_4_hydrogen_rates():
    s = _make_session()
    seed_pricing_table(s)
    for provider in ("gemini", "antigravity"):
        row = _row(s, provider, "gemini-4-hydrogen", date(2026, 11, 18))
        assert row is not None
        assert (
            row.input_per_mtok,
            row.output_per_mtok,
            row.cache_read_per_mtok,
            row.cache_create_per_mtok,
        ) == (1.50, 7.50, 0.075, 0.0)


def test_seed_gemini_4_carbon_promo_then_list_price():
    s = _make_session()
    seed_pricing_table(s)
    for provider in ("gemini", "antigravity"):
        promo = _row(s, provider, "gemini-4-carbon", date(2026, 11, 30))
        assert promo is not None
        assert (
            promo.input_per_mtok,
            promo.output_per_mtok,
            promo.cache_read_per_mtok,
            promo.cache_create_per_mtok,
        ) == (2.00, 10.00, 0.10, 0.0)
        listed = _row(s, provider, "gemini-4-carbon", date(2026, 12, 1))
        assert listed is not None
        assert (
            listed.input_per_mtok,
            listed.output_per_mtok,
            listed.cache_read_per_mtok,
            listed.cache_create_per_mtok,
        ) == (4.00, 20.00, 0.20, 0.0)


def test_seed_gemini_4_neon_rates():
    s = _make_session()
    seed_pricing_table(s)
    for provider in ("gemini", "antigravity"):
        row = _row(s, provider, "gemini-4-neon", date(2026, 11, 18))
        assert row is not None
        assert (
            row.input_per_mtok,
            row.output_per_mtok,
            row.cache_read_per_mtok,
            row.cache_create_per_mtok,
        ) == (3.00, 15.00, 0.15, 0.0)


def test_seed_gemini_helium_rates():
    s = _make_session()
    seed_pricing_table(s)
    for provider in ("gemini", "antigravity"):
        row = _row(s, provider, "gemini-4-helium", date(2026, 12, 21))
        assert row is not None
        assert (
            row.input_per_mtok,
            row.output_per_mtok,
            row.cache_read_per_mtok,
            row.cache_create_per_mtok,
        ) == (1.50, 7.50, 0.075, 0.0)


@pytest.mark.parametrize(
    ("model_id", "input_rate", "output_rate", "cache_read_rate", "cache_create_rate"),
    [
        ("gemini-4-hydrogen", 1.50, 7.50, 0.075, 1.875),
        ("gemini-4-carbon", 4.00, 20.00, 0.20, 5.00),
        ("gemini-4-neon", 3.00, 15.00, 0.15, 3.75),
        ("gemini-4-helium", 1.50, 7.50, 0.075, 1.875),
    ],
)
def test_seed_gemini_4_cache_writes_from_2027_01_12(
    model_id: str,
    input_rate: float,
    output_rate: float,
    cache_read_rate: float,
    cache_create_rate: float,
):
    s = _make_session()
    seed_pricing_table(s)
    for provider in ("gemini", "antigravity"):
        before = _row(s, provider, model_id, date(2027, 1, 11))
        assert before is not None
        assert before.cache_create_per_mtok == 0.0

        after = _row(s, provider, model_id, date(2027, 1, 12))
        assert after is not None
        assert (
            after.input_per_mtok,
            after.output_per_mtok,
            after.cache_read_per_mtok,
            after.cache_create_per_mtok,
        ) == (input_rate, output_rate, cache_read_rate, cache_create_rate)


@pytest.mark.parametrize(
    ("raw", "canonical"),
    [
        ("gemini-2.5-flash", "flash-2.5"),
        ("gemini-2.5-pro", "pro-2.5"),
        ("gemini-2.5-flash-lite", "flash-lite-2.5"),
    ],
)
def test_seed_gemini_raw_2_5_aliases_match_their_canonical_rows(raw, canonical):
    s = _make_session()
    seed_pricing_table(s)
    alias = _row(s, "gemini", raw, date(2026, 10, 2))
    base = _row(s, "gemini", canonical, date(2026, 10, 2))
    assert alias is not None and base is not None
    assert (alias.input_per_mtok, alias.output_per_mtok, alias.cache_read_per_mtok) == (
        base.input_per_mtok,
        base.output_per_mtok,
        base.cache_read_per_mtok,
    )


def test_seed_opencode_and_anthropic_claude_haiku_rates():
    s = _make_session()
    seed_pricing_table(s)
    for provider_id in ("opencode", "anthropic"):
        row = _row(s, provider_id, "claude-haiku-4.5", date(2026, 9, 1))
        assert row is not None, f"missing {provider_id}/claude-haiku-4.5"
        assert (row.input_per_mtok, row.output_per_mtok, row.cache_read_per_mtok) == (
            1.00,
            5.00,
            0.10,
        )


# ── MiniMax pricing rows ───────────────────────────────────────────────────────


def test_seed_minimax_m31_flash_rates():
    """Per https://platform.minimax.io/docs/pricing/overview (checked 2026-10-20).

    M3.1 Flash shipped 2026-10-19. The pricing page lists it flat — outside
    the Standard/Priority tabs that carry M3's context-length tiers — and
    publishes no cache-write rate, so cache_create stays 0.0.
    """
    s = _make_session()
    seed_pricing_table(s)
    row = s.exec(
        select(ProviderPricing).where(
            ProviderPricing.provider_id == "minimax",
            ProviderPricing.model_id == "MiniMax-M3.1-Flash",
        )
    ).first()
    assert row is not None
    assert row.input_per_mtok == 0.15
    assert row.output_per_mtok == 0.60
    assert row.cache_read_per_mtok == 0.015
    assert row.cache_create_per_mtok == 0.0
    assert row.effective_from.isoformat() == "2026-10-19"


def test_seed_minimax_m31_flash_resolves_for_the_lowercase_opencode_spelling():
    """OpenCode reports `minimax-m3.1-flash`; the canonical row is keyed on
    "MiniMax-M3.1-Flash", so the lowercase id has to reach it through the
    cost_calculator's case-insensitive fallback rather than billing $0."""
    s = _make_session()
    seed_pricing_table(s)
    row = _row(s, "minimax", "minimax-m3.1-flash", date(2026, 10, 20))
    assert row is not None
    assert row.model_id == "MiniMax-M3.1-Flash"
    assert row.input_per_mtok == 0.15


def test_seed_minimax_m31_flash_free_variant_has_no_row():
    """The `-free` spellings stay unseeded on purpose — OpenCode's free route
    is priced at $0, not at the M3.1-Flash API rate (see the Data Health
    `unpriced_models` check, which excludes these outright).

    No row is seeded for either casing, and the cost calculator's
    segment-trim fallback is skipped for free-tier ids, so neither spelling
    can reach the paid row.
    """
    s = _make_session()
    seed_pricing_table(s)
    for model_id in ("minimax-m3.1-flash-free", "MiniMax-M3.1-Flash-free"):
        row = s.exec(
            select(ProviderPricing).where(
                ProviderPricing.provider_id == "minimax",
                ProviderPricing.model_id == model_id,
            )
        ).first()
        assert row is None, model_id
        assert _row(s, "minimax", model_id, date(2026, 10, 20)) is None, model_id


def test_seed_chatgpt_gpt6_1_terra_rates():
    s = _make_session()
    seed_pricing_table(s)
    row = s.exec(
        select(ProviderPricing).where(
            ProviderPricing.provider_id == "chatgpt",
            ProviderPricing.model_id == "gpt-6.1-terra",
        )
    ).first()
    assert row is not None
    assert row.input_per_mtok == 1.00
    assert row.output_per_mtok == 5.00
    assert row.cache_read_per_mtok == 0.05
    assert row.cache_create_per_mtok == 1.25


def test_seed_opencode_routed_aliases_match_canonical_rows():
    """OpenCode-routed MiniMax/Kimi rows must track their canonical provider's rates.

    Alias rows are backdated, so compare the rate in effect at every canonical
    revision date rather than the newest row alone — a repriced canonical row
    with no matching alias revision must fail here.
    """
    s = _make_session()
    seed_pricing_table(s)

    def revisions(provider: str, model: str) -> list[ProviderPricing]:
        rows = list(
            s.exec(
                select(ProviderPricing)
                .where(
                    ProviderPricing.provider_id == provider,
                    ProviderPricing.model_id == model,
                )
                .order_by(ProviderPricing.effective_from)  # type: ignore[arg-type]
            )
        )
        assert rows, (provider, model)
        return rows

    def rates(r: ProviderPricing) -> tuple[float, float, float, float]:
        return (
            r.input_per_mtok,
            r.output_per_mtok,
            r.cache_read_per_mtok,
            r.cache_create_per_mtok,
        )

    for alias, canonical in (
        (("opencode", "minimax-m3"), ("minimax", "MiniMax-M3")),
        (("opencode", "minimax-m3.1-flash"), ("minimax", "MiniMax-M3.1-Flash")),
        (("opencode", "kimi-for-coding"), ("kimi_coding", "kimi-for-coding")),
    ):
        alias_rows = revisions(*alias)
        for canon in revisions(*canonical):
            in_effect = [a for a in alias_rows if a.effective_from <= canon.effective_from]
            assert in_effect, (alias, canon.effective_from)
            assert rates(in_effect[-1]) == rates(canon), (alias, canon.effective_from)


def test_seed_anthropic_haiku_5_5_long_prompt_tier():
    row = _anthropic_row("haiku-5.5")
    assert row.long_prompt_threshold_tokens == 100_000
    assert row.long_input_per_mtok == 0.50
    assert row.long_output_per_mtok == 2.50
    assert row.long_cache_read_per_mtok == 0.05
    assert row.long_cache_create_per_mtok == 0.625
    assert row.long_cache_create_1h_per_mtok == 1.00
    # No other anthropic model gets a tier.
    s = _make_session()
    seed_pricing_table(s)
    tiered = s.exec(
        select(ProviderPricing).where(
            ProviderPricing.provider_id == "anthropic",
            ProviderPricing.long_prompt_threshold_tokens.is_not(None),  # type: ignore[union-attr]
        )
    ).all()
    assert [r.model_id for r in tiered] == ["haiku-5.5"]


def _haiku_55_row(s) -> ProviderPricing:
    return s.exec(
        select(ProviderPricing).where(
            ProviderPricing.provider_id == "anthropic",
            ProviderPricing.model_id == "haiku-5.5",
        )
    ).one()


def test_seed_backfills_the_haiku_5_5_tier_on_an_existing_row():
    s = _make_session()
    seed_pricing_table(s)
    row = _haiku_55_row(s)
    row.long_prompt_threshold_tokens = None
    row.long_input_per_mtok = None
    row.long_output_per_mtok = None
    row.long_cache_read_per_mtok = None
    row.long_cache_create_per_mtok = None
    row.long_cache_create_1h_per_mtok = None
    s.add(row)
    s.commit()
    seed_pricing_table(s)
    s.expire_all()
    row = _haiku_55_row(s)
    assert row.long_prompt_threshold_tokens == 100_000
    assert row.long_input_per_mtok == 0.50
    assert row.long_cache_create_1h_per_mtok == 1.00


def test_seed_keeps_a_hand_tuned_haiku_5_5_tier():
    s = _make_session()
    seed_pricing_table(s)
    row = _haiku_55_row(s)
    row.long_input_per_mtok = 0.75
    row.long_prompt_threshold_tokens = 50_000
    row.long_output_per_mtok = None
    s.add(row)
    s.commit()
    seed_pricing_table(s)
    s.expire_all()
    row = _haiku_55_row(s)
    assert row.long_input_per_mtok == 0.75
    assert row.long_prompt_threshold_tokens == 50_000
    assert row.long_output_per_mtok is None
