"""Seed provider_pricing with current public rates.

Add new rows (don't modify existing) when prices change — the
effective_from column is the natural version key.
"""

from datetime import date

from sqlmodel import Session, select

from app.models.db import ProviderPricing

PRICING_SEED: list[dict] = [
    # Anthropic Claude (Fable 5, Sonnet 4.5, Opus 4.5, Haiku 4.5)
    {
        "provider_id": "anthropic",
        "model_id": "fable",
        "effective_from": "2025-09-01",
        "input_per_mtok": 10.00,
        "output_per_mtok": 50.00,
        "cache_read_per_mtok": 1.00,
        "cache_create_per_mtok": 12.50,  # 5m TTL writes: 1.25x input
        "cache_create_1h_per_mtok": 20.00,  # 1h TTL writes: 2x input
        "notes": "Fable 5",
    },
    {
        "provider_id": "anthropic",
        "model_id": "sonnet",
        "effective_from": "2025-09-01",
        "input_per_mtok": 3.00,
        "output_per_mtok": 15.00,
        "cache_read_per_mtok": 0.30,
        "cache_create_per_mtok": 3.75,  # 5m TTL writes: 1.25x input
        "cache_create_1h_per_mtok": 6.00,  # 1h TTL writes: 2x input
        "notes": "Sonnet 4.5",
    },
    # Versioned rows (exact match wins over the bare-family fallback in
    # cost_calculator). Rates per platform.claude.com/docs/en/about-claude/pricing
    # and opencode.ai/docs/zen, cross-checked 2026-10-03; both agree.
    # effective_from is deliberately early: these ids only appear in usage after
    # the model exists, so the exact release date is irrelevant.
    {
        "provider_id": "anthropic",
        "model_id": "fable-5.1",
        "effective_from": "2026-01-01",
        "input_per_mtok": 10.00,
        "output_per_mtok": 50.00,
        "cache_read_per_mtok": 0.25,  # 0.025x input (Fable 5 is 0.1x = $1.00)
        "cache_create_per_mtok": 12.50,  # 5m TTL writes: 1.25x input
        "cache_create_1h_per_mtok": 20.00,  # 1h TTL writes: 2x input
        "notes": "Fable 5.1 — same as Fable 5 except cache reads at 0.025x input",
    },
    {
        "provider_id": "anthropic",
        "model_id": "fable-5.2",
        "effective_from": "2026-01-01",
        "input_per_mtok": 8.00,
        "output_per_mtok": 40.00,
        "cache_read_per_mtok": 0.20,  # 0.025x input
        "cache_create_per_mtok": 10.00,  # 5m TTL writes: 1.25x input
        "cache_create_1h_per_mtok": 16.00,  # 1h TTL writes: 2x input
        "notes": "Fable 5.2 — $8/$40, cheaper than Fable 5.1 ($10/$50); cache reads at 0.025x input",
    },
    {
        "provider_id": "anthropic",
        "model_id": "opus-5.5",
        "effective_from": "2026-01-01",
        "input_per_mtok": 4.00,
        "output_per_mtok": 20.00,
        "cache_read_per_mtok": 0.20,  # 0.05x input (other Opus: 0.1x)
        "cache_create_per_mtok": 5.00,  # 5m TTL writes: 1.25x input
        "cache_create_1h_per_mtok": 8.00,  # 1h TTL writes: 2x input
        "notes": "Opus 5.5 — cheaper than Opus 5 ($5/$25); cache reads at 0.05x input",
    },
    {
        "provider_id": "anthropic",
        "model_id": "sonnet-5",
        "effective_from": "2026-01-01",
        "input_per_mtok": 2.00,
        "output_per_mtok": 10.00,
        "cache_read_per_mtok": 0.20,
        "cache_create_per_mtok": 2.50,  # 5m TTL writes: 1.25x input
        "cache_create_1h_per_mtok": 4.00,  # 1h TTL writes: 2x input
        "notes": "Sonnet 5 — $2/$10 (introductory price made permanent; the "
        "scheduled 2026-09-01 increase to $3/$15 will not occur)",
    },
    {
        "provider_id": "anthropic",
        "model_id": "sonnet-5.5",
        "effective_from": "2026-01-01",
        "input_per_mtok": 2.00,
        "output_per_mtok": 10.00,
        "cache_read_per_mtok": 0.10,  # 0.05x input (like Opus 5.5; Sonnet 5 is 0.1x)
        "cache_create_per_mtok": 2.50,  # 5m TTL writes: 1.25x input
        "cache_create_1h_per_mtok": 4.00,  # 1h TTL writes: 2x input
        "notes": "Sonnet 5.5 — same as Sonnet 5 except cache reads at 0.05x input",
    },
    {
        "provider_id": "anthropic",
        "model_id": "haiku-5.5",
        "effective_from": "2026-01-01",
        "input_per_mtok": 0.10,
        "output_per_mtok": 0.50,
        "cache_read_per_mtok": 0.01,  # 0.1x input
        "cache_create_per_mtok": 0.125,  # 5m TTL writes: 1.25x input
        "cache_create_1h_per_mtok": 0.20,  # 1h TTL writes: 2x input
        # Prompts over 100,000 tokens (input + cache read + cache create) bill
        # the whole event at the long-prompt rates.
        "long_prompt_threshold_tokens": 100_000,
        "long_input_per_mtok": 0.50,
        "long_output_per_mtok": 2.50,
        "long_cache_read_per_mtok": 0.05,
        "long_cache_create_per_mtok": 0.625,
        "long_cache_create_1h_per_mtok": 1.00,
        "notes": "Haiku 5.5 — $0.10/$0.50 up to 100k-token prompts, long-prompt tier above",
    },
    {
        "provider_id": "anthropic",
        "model_id": "opus",
        "effective_from": "2025-09-01",
        "input_per_mtok": 5.00,
        "output_per_mtok": 25.00,
        "cache_read_per_mtok": 0.50,
        "cache_create_per_mtok": 6.25,  # 5m TTL writes: 1.25x input
        "cache_create_1h_per_mtok": 10.00,  # 1h TTL writes: 2x input
        "notes": "Opus 4.x effective rate",
    },
    {
        "provider_id": "anthropic",
        "model_id": "haiku",
        "effective_from": "2025-09-01",
        "input_per_mtok": 1.00,
        "output_per_mtok": 5.00,
        "cache_read_per_mtok": 0.10,
        "cache_create_per_mtok": 1.25,  # 5m TTL writes: 1.25x input
        "cache_create_1h_per_mtok": 2.00,  # 1h TTL writes: 2x input
        "notes": "Haiku 4.5 effective rate",
    },
    {
        "provider_id": "anthropic",
        "model_id": "claude-haiku-4.5",
        "effective_from": "2025-09-01",
        "input_per_mtok": 1.00,
        "output_per_mtok": 5.00,
        "cache_read_per_mtok": 0.10,
        "cache_create_per_mtok": 1.25,
        "cache_create_1h_per_mtok": 2.00,
        "notes": "Haiku 4.5 full name alias",
    },
    # OpenAI ChatGPT / Codex (GPT-5 series)
    {
        "provider_id": "chatgpt",
        "model_id": "gpt-5",
        "effective_from": "2025-08-01",
        "input_per_mtok": 1.25,
        "output_per_mtok": 10.00,
        "cache_read_per_mtok": 0.125,
        "cache_create_per_mtok": 0.0,
        "notes": "GPT-5 standard (rates per developers.openai.com/api/docs/pricing)",
    },
    {
        "provider_id": "chatgpt",
        "model_id": "codex",
        "effective_from": "2025-08-01",
        "input_per_mtok": 5.00,
        "output_per_mtok": 15.00,
        "cache_read_per_mtok": 1.25,
        "cache_create_per_mtok": 0.0,
        "notes": "GPT-5 Codex (Plus tier)",
    },
    # OpenAI ChatGPT — gpt-5.x series (rates per openai.com/api/pricing, 2026-05-01)
    {
        "provider_id": "chatgpt",
        "model_id": "gpt-5.5",
        "effective_from": "2026-05-01",
        "input_per_mtok": 5.00,
        "output_per_mtok": 30.00,
        "cache_read_per_mtok": 0.50,
        "cache_create_per_mtok": 0.0,
        "notes": "GPT-5.5 standard",
    },
    {
        "provider_id": "chatgpt",
        "model_id": "gpt-5.5-pro",
        "effective_from": "2026-05-01",
        "input_per_mtok": 30.00,
        "output_per_mtok": 180.00,
        "cache_read_per_mtok": 0.0,
        "cache_create_per_mtok": 0.0,
        "notes": "GPT-5.5 Pro",
    },
    {
        "provider_id": "chatgpt",
        "model_id": "gpt-5.4",
        "effective_from": "2026-05-01",
        "input_per_mtok": 2.50,
        "output_per_mtok": 15.00,
        "cache_read_per_mtok": 0.25,
        "cache_create_per_mtok": 0.0,
        "notes": "GPT-5.4 standard",
    },
    {
        "provider_id": "chatgpt",
        "model_id": "gpt-5.4-mini",
        "effective_from": "2026-05-01",
        "input_per_mtok": 0.75,
        "output_per_mtok": 4.50,
        "cache_read_per_mtok": 0.075,
        "cache_create_per_mtok": 0.0,
        "notes": "GPT-5.4 Mini",
    },
    {
        "provider_id": "chatgpt",
        "model_id": "gpt-5.4-nano",
        "effective_from": "2026-05-01",
        "input_per_mtok": 0.20,
        "output_per_mtok": 1.25,
        "cache_read_per_mtok": 0.02,
        "cache_create_per_mtok": 0.0,
        "notes": "GPT-5.4 Nano",
    },
    {
        "provider_id": "chatgpt",
        "model_id": "gpt-5.4-pro",
        "effective_from": "2026-05-01",
        "input_per_mtok": 30.00,
        "output_per_mtok": 180.00,
        "cache_read_per_mtok": 0.0,
        "cache_create_per_mtok": 0.0,
        "notes": "GPT-5.4 Pro",
    },
    {
        "provider_id": "chatgpt",
        "model_id": "codex",
        "effective_from": "2026-05-01",
        "input_per_mtok": 1.75,
        "output_per_mtok": 14.00,
        "cache_read_per_mtok": 0.175,
        "cache_create_per_mtok": 0.0,
        "notes": "gpt-5.3-codex (Standard)",
    },
    # OpenAI ChatGPT — gpt-5.6 codenamed generation (rates per
    # developers.openai.com/api/docs/pricing, checked 2026-09-09). Runway now
    # preserves the full slug (see _normalize_chatgpt_model) instead of
    # collapsing codenames to their bare version, so each needs its own row.
    #
    # Cache-write pricing: as of the 2026-09 pricing-page check, OpenAI
    # publishes a non-zero cache-write rate ONLY for this gpt-5.6/gpt-6
    # generation, at 1.25x the model's input rate (same multiple Anthropic
    # uses for its 5m-TTL writes). Every other chatgpt row in this seed
    # deliberately stays at cache_create_per_mtok=0.0 — the pricing page
    # shows no cache-write column for those older models (issue #369).
    {
        "provider_id": "chatgpt",
        "model_id": "gpt-6.3-astra",
        "effective_from": "2026-12-01",
        "input_per_mtok": 8.00,
        "output_per_mtok": 40.00,
        "cache_read_per_mtok": 0.40,
        "cache_create_per_mtok": 10.00,  # 1.25x input (30m retention)
        "long_prompt_threshold_tokens": 272_000,
        "long_input_per_mtok": 16.00,  # 2x input above 272K
        "long_output_per_mtok": 60.00,  # 1.5x output above 272K
        "long_cache_read_per_mtok": 0.80,  # 2x cached input above 272K
        "long_cache_create_per_mtok": 20.00,  # 2x cache write above 272K
        "long_cache_create_1h_per_mtok": None,  # falls back to long_cache_create_per_mtok
        "notes": "GPT-6.3 Astra (rates per developers.openai.com/api/docs/pricing, "
        "checked 2026-12-15; same as gpt-6.2-astra; >272K long-context tier modeled)",
    },
    {
        "provider_id": "chatgpt",
        "model_id": "gpt-6.2-astra",
        "effective_from": "2026-11-01",
        "input_per_mtok": 8.00,
        "output_per_mtok": 40.00,
        "cache_read_per_mtok": 0.40,
        "cache_create_per_mtok": 10.00,  # 1.25x input (30m retention)
        "long_prompt_threshold_tokens": 272_000,
        "long_input_per_mtok": 16.00,  # 2x input above 272K
        "long_output_per_mtok": 60.00,  # 1.5x output above 272K
        "long_cache_read_per_mtok": 0.80,  # 2x cached input above 272K
        "long_cache_create_per_mtok": 20.00,  # 2x cache write above 272K
        "long_cache_create_1h_per_mtok": None,  # falls back to long_cache_create_per_mtok
        "notes": "GPT-6.2 Astra (rates per developers.openai.com/api/docs/pricing, "
        "checked 2026-11-18; >272K long-context tier modeled)",
    },
    {
        "provider_id": "chatgpt",
        "model_id": "gpt-6.2-sol",
        "effective_from": "2026-11-01",
        "input_per_mtok": 2.00,
        "output_per_mtok": 10.00,
        "cache_read_per_mtok": 0.10,
        "cache_create_per_mtok": 2.50,  # 1.25x input (30m retention)
        "long_prompt_threshold_tokens": 272_000,
        "long_input_per_mtok": 4.00,  # 2x input above 272K
        "long_output_per_mtok": 15.00,  # 1.5x output above 272K
        "long_cache_read_per_mtok": 0.20,  # 2x cached input above 272K
        "long_cache_create_per_mtok": 5.00,  # 2x cache write above 272K
        "long_cache_create_1h_per_mtok": None,  # falls back to long_cache_create_per_mtok
        "notes": "GPT-6.2 Sol (rates per developers.openai.com/api/docs/pricing, "
        "checked 2026-11-18; >272K long-context tier modeled)",
    },
    {
        "provider_id": "chatgpt",
        "model_id": "gpt-6-astra",
        "effective_from": "2026-09-01",
        "input_per_mtok": 10.00,
        "output_per_mtok": 50.00,
        "cache_read_per_mtok": 1.00,
        "cache_create_per_mtok": 12.50,  # 1.25x input
        "notes": "GPT-6 Astra",
    },
    {
        "provider_id": "chatgpt",
        "model_id": "gpt-6-sol",
        "effective_from": "2026-09-01",
        "input_per_mtok": 2.00,
        "output_per_mtok": 10.00,
        "cache_read_per_mtok": 0.20,
        "cache_create_per_mtok": 2.50,  # 1.25x input
        "notes": "GPT-6 Sol (rates per developers.openai.com/api/docs/pricing, checked 2026-09-27)",
    },
    {
        "provider_id": "chatgpt",
        "model_id": "gpt-6.1-sol",
        "effective_from": "2026-09-01",
        "input_per_mtok": 2.00,
        "output_per_mtok": 10.00,
        "cache_read_per_mtok": 0.10,  # half of gpt-6-sol's $0.20
        "cache_create_per_mtok": 2.50,  # 1.25x input
        "notes": "GPT-6.1 Sol (rates per developers.openai.com/api/docs/pricing "
        "and opencode.ai/docs/zen, checked 2026-10-03) — same as gpt-6-sol "
        "except cached input is $0.10",
    },
    {
        "provider_id": "chatgpt",
        "model_id": "gpt-6.1-terra",
        "effective_from": "2026-09-01",
        "input_per_mtok": 1.00,
        "output_per_mtok": 5.00,
        "cache_read_per_mtok": 0.05,
        "cache_create_per_mtok": 1.25,  # 1.25x input
        "notes": "GPT-6.1 Terra (rates per developers.openai.com/api/docs/pricing, "
        "checked 2026-10-30); >272K long-context tier not modeled",
    },
    {
        "provider_id": "chatgpt",
        "model_id": "gpt-6-luna",
        "effective_from": "2026-09-01",
        "input_per_mtok": 0.10,
        "output_per_mtok": 0.50,
        "cache_read_per_mtok": 0.01,
        "cache_create_per_mtok": 0.125,  # 1.25x input
        "notes": "GPT-6 Luna (rates per developers.openai.com/api/docs/pricing, checked 2026-09-27)",
    },
    {
        "provider_id": "chatgpt",
        "model_id": "gpt-5.6-sol",
        "effective_from": "2026-09-01",
        "input_per_mtok": 4.00,
        "output_per_mtok": 20.00,
        "cache_read_per_mtok": 0.40,
        "cache_create_per_mtok": 5.00,  # 1.25x input
        "notes": (
            "GPT-5.6 Sol — promotional pricing, published as valid at least "
            "through 2026-11-21; recheck and version a new effective_from row "
            "after that date"
        ),
    },
    {
        "provider_id": "chatgpt",
        "model_id": "gpt-5.6",
        "effective_from": "2026-09-01",
        "input_per_mtok": 4.00,
        "output_per_mtok": 20.00,
        "cache_read_per_mtok": 0.40,
        "cache_create_per_mtok": 5.00,  # 1.25x input, inherited from gpt-5.6-sol
        "notes": (
            "Bare gpt-5.6 — events from before the extractor started "
            "preserving the codename suffix (see the 2026-09-09 note above); "
            "rate inherited from gpt-5.6-sol, the generation's standard tier "
            "(not separately published, same convention as gpt-5-codex below)"
        ),
    },
    {
        "provider_id": "chatgpt",
        "model_id": "gpt-5.6-terra",
        "effective_from": "2026-09-01",
        "input_per_mtok": 2.00,
        "output_per_mtok": 12.00,
        "cache_read_per_mtok": 0.20,
        "cache_create_per_mtok": 2.50,  # 1.25x input
        "notes": "GPT-5.6 Terra",
    },
    {
        "provider_id": "chatgpt",
        "model_id": "gpt-5.6-luna",
        "effective_from": "2026-09-01",
        "input_per_mtok": 0.20,
        "output_per_mtok": 1.20,
        "cache_read_per_mtok": 0.02,
        "cache_create_per_mtok": 0.25,  # 1.25x input
        "notes": "GPT-5.6 Luna",
    },
    # OpenAI ChatGPT — gpt-5.4 / gpt-5.4-mini backdated to 2025-08-01. The
    # 2026-05-01 rows above (same rates) postdate this generation's actual
    # usage window (observed events run 2026-04-04 through 2026-04-28), so
    # without this row every gpt-5.4/-mini event before May 1st priced at
    # $0 — roughly half of all chatgpt events at the time this was found.
    {
        "provider_id": "chatgpt",
        "model_id": "gpt-5.4",
        "effective_from": "2025-08-01",
        "input_per_mtok": 2.50,
        "output_per_mtok": 15.00,
        "cache_read_per_mtok": 0.25,
        "cache_create_per_mtok": 0.0,
        "notes": "GPT-5.4 standard (backdated — see 2026-05-01 row's comment)",
    },
    {
        "provider_id": "chatgpt",
        "model_id": "gpt-5.4-mini",
        "effective_from": "2025-08-01",
        "input_per_mtok": 0.75,
        "output_per_mtok": 4.50,
        "cache_read_per_mtok": 0.075,
        "cache_create_per_mtok": 0.0,
        "notes": "GPT-5.4 Mini (backdated — see 2026-05-01 row's comment)",
    },
    # OpenAI ChatGPT — legacy ids never previously seeded (fell through to the
    # bare "gpt-5"/"codex" bucket before full-slug preservation). Backdated to
    # 2025-08-01 so historical events under these exact ids price instead of
    # falling to $0 — this applies current published rates retroactively,
    # which is the best available option with no historical price series.
    {
        "provider_id": "chatgpt",
        "model_id": "gpt-5.1",
        "effective_from": "2025-08-01",
        "input_per_mtok": 1.25,
        "output_per_mtok": 10.00,
        "cache_read_per_mtok": 0.125,
        "cache_create_per_mtok": 0.0,
        "notes": "GPT-5.1 standard",
    },
    {
        "provider_id": "chatgpt",
        "model_id": "gpt-5.2",
        "effective_from": "2025-08-01",
        "input_per_mtok": 1.75,
        "output_per_mtok": 14.00,
        "cache_read_per_mtok": 0.175,
        "cache_create_per_mtok": 0.0,
        "notes": "GPT-5.2 standard",
    },
    {
        "provider_id": "chatgpt",
        "model_id": "gpt-5-mini",
        "effective_from": "2025-08-01",
        "input_per_mtok": 0.25,
        "output_per_mtok": 2.00,
        "cache_read_per_mtok": 0.025,
        "cache_create_per_mtok": 0.0,
        "notes": "GPT-5 Mini",
    },
    {
        "provider_id": "chatgpt",
        "model_id": "gpt-5-nano",
        "effective_from": "2025-08-01",
        "input_per_mtok": 0.05,
        "output_per_mtok": 0.40,
        "cache_read_per_mtok": 0.005,
        "cache_create_per_mtok": 0.0,
        "notes": "GPT-5 Nano",
    },
    {
        "provider_id": "chatgpt",
        "model_id": "gpt-5.3-codex",
        "effective_from": "2025-08-01",
        "input_per_mtok": 1.75,
        "output_per_mtok": 14.00,
        "cache_read_per_mtok": 0.175,
        "cache_create_per_mtok": 0.0,
        "notes": "gpt-5.3-codex (Standard)",
    },
    # OpenAI ChatGPT — other codex slugs. Not separately published; the
    # pricing page lists only gpt-5.3-codex, so these inherit its rate rather
    # than falling through to $0 now that full slugs are preserved (previously
    # they all normalized to the bare "codex" bucket above, which is priced).
    {
        "provider_id": "chatgpt",
        "model_id": "gpt-5-codex",
        "effective_from": "2025-08-01",
        "input_per_mtok": 1.75,
        "output_per_mtok": 14.00,
        "cache_read_per_mtok": 0.175,
        "cache_create_per_mtok": 0.0,
        "notes": "rate inherited from gpt-5.3-codex — not separately published",
    },
    {
        "provider_id": "chatgpt",
        "model_id": "gpt-5.1-codex",
        "effective_from": "2025-08-01",
        "input_per_mtok": 1.75,
        "output_per_mtok": 14.00,
        "cache_read_per_mtok": 0.175,
        "cache_create_per_mtok": 0.0,
        "notes": "rate inherited from gpt-5.3-codex — not separately published",
    },
    {
        "provider_id": "chatgpt",
        "model_id": "gpt-5.1-codex-max",
        "effective_from": "2025-08-01",
        "input_per_mtok": 1.75,
        "output_per_mtok": 14.00,
        "cache_read_per_mtok": 0.175,
        "cache_create_per_mtok": 0.0,
        "notes": "rate inherited from gpt-5.3-codex — not separately published",
    },
    # Google Gemini — coarse buckets kept for legacy events ingested before the
    # extractor split into versioned ids. New events go to *-2.5 / *-3.1-preview.
    {
        "provider_id": "gemini",
        "model_id": "pro",
        "effective_from": "2025-09-01",
        "input_per_mtok": 1.25,
        "output_per_mtok": 10.00,
        "cache_read_per_mtok": 0.125,
        "cache_create_per_mtok": 0.0,
        "notes": "DEPRECATED — legacy bucket, superseded by pro-2.5 from 2026-05-17",
    },
    {
        "provider_id": "gemini",
        "model_id": "flash",
        "effective_from": "2025-09-01",
        "input_per_mtok": 0.30,
        "output_per_mtok": 2.50,
        "cache_read_per_mtok": 0.03,
        "cache_create_per_mtok": 0.0,
        "notes": "DEPRECATED — legacy bucket, superseded by flash-2.5 from 2026-05-17",
    },
    {
        "provider_id": "gemini",
        "model_id": "flash-lite",
        "effective_from": "2025-09-01",
        "input_per_mtok": 0.10,
        "output_per_mtok": 0.40,
        "cache_read_per_mtok": 0.01,
        "cache_create_per_mtok": 0.0,
        "notes": "DEPRECATED — legacy bucket, superseded by flash-lite-2.5 from 2026-05-17",
    },
    # Official rates per https://ai.google.dev/gemini-api/docs/pricing (paid tier,
    # text/image/video). Backdated to 2025-09-01 (when 2.5 first appeared in this
    # seed) so historical events relabeled by scripts/fix_gemini_model_ids.py
    # find a matching pricing row — the rates themselves haven't changed; the
    # original seed just had the wrong cache-read values.
    # Tiered >200K-token pricing is not modeled (schema would need a tier
    # column); 2.5 Pro long-context calls undercount slightly.
    {
        "provider_id": "gemini",
        "model_id": "pro-2.5",
        "effective_from": "2025-09-01",
        "input_per_mtok": 1.25,
        "output_per_mtok": 10.00,
        "cache_read_per_mtok": 0.125,
        "cache_create_per_mtok": 0.0,
        "notes": "Gemini 2.5 Pro",
    },
    {
        "provider_id": "gemini",
        "model_id": "flash-2.5",
        "effective_from": "2025-09-01",
        "input_per_mtok": 0.30,
        "output_per_mtok": 2.50,
        "cache_read_per_mtok": 0.03,
        "cache_create_per_mtok": 0.0,
        "notes": "Gemini 2.5 Flash",
    },
    {
        "provider_id": "gemini",
        "model_id": "flash-lite-2.5",
        "effective_from": "2025-09-01",
        "input_per_mtok": 0.10,
        "output_per_mtok": 0.40,
        "cache_read_per_mtok": 0.01,
        "cache_create_per_mtok": 0.0,
        "notes": "Gemini 2.5 Flash Lite",
    },
    # Gemini 3.x — standard tier, text/image/video, prompts ≤200K tokens
    # (https://ai.google.dev/gemini-api/docs/pricing). Tiered >200K pricing
    # isn't modeled by this schema; long-context calls undercount slightly.
    # Backdated to 2025-09-01 (matching the 2.5 family) so events relabeled
    # by scripts/fix_gemini_3x_relabel.py find a matching pricing row —
    # Google's rate hasn't changed since these models launched. The 2026-05-17
    # row is kept as the "current" anchor in case future rate changes are
    # added with a later effective_from.
    {
        "provider_id": "gemini",
        "model_id": "pro-3.1-preview",
        "effective_from": "2025-09-01",
        "input_per_mtok": 2.00,
        "output_per_mtok": 12.00,
        "cache_read_per_mtok": 0.20,
        "cache_create_per_mtok": 0.0,
        "notes": "Gemini 3.1 Pro Preview",
    },
    {
        "provider_id": "gemini",
        "model_id": "pro-3.1-preview",
        "effective_from": "2026-05-17",
        "input_per_mtok": 2.00,
        "output_per_mtok": 12.00,
        "cache_read_per_mtok": 0.20,
        "cache_create_per_mtok": 0.0,
        "notes": "Gemini 3.1 Pro Preview",
    },
    {
        "provider_id": "gemini",
        "model_id": "flash-3-preview",
        "effective_from": "2025-09-01",
        "input_per_mtok": 0.50,
        "output_per_mtok": 3.00,
        "cache_read_per_mtok": 0.05,
        "cache_create_per_mtok": 0.0,
        "notes": "Gemini 3 Flash Preview",
    },
    {
        "provider_id": "gemini",
        "model_id": "flash-3-preview",
        "effective_from": "2026-05-17",
        "input_per_mtok": 0.50,
        "output_per_mtok": 3.00,
        "cache_read_per_mtok": 0.05,
        "cache_create_per_mtok": 0.0,
        "notes": "Gemini 3 Flash Preview",
    },
    {
        "provider_id": "gemini",
        "model_id": "flash-lite-3.1",
        "effective_from": "2025-09-01",
        "input_per_mtok": 0.25,
        "output_per_mtok": 1.50,
        "cache_read_per_mtok": 0.025,
        "cache_create_per_mtok": 0.0,
        "notes": "Gemini 3.1 Flash-Lite",
    },
    {
        "provider_id": "gemini",
        "model_id": "flash-lite-3.1",
        "effective_from": "2026-05-17",
        "input_per_mtok": 0.25,
        "output_per_mtok": 1.50,
        "cache_read_per_mtok": 0.025,
        "cache_create_per_mtok": 0.0,
        "notes": "Gemini 3.1 Flash-Lite",
    },
    # Raw-id aliases: the Hermes extractor used to emit un-normalized Gemini model
    # ids (it now normalizes them), so events ingested earlier still carry the raw
    # id. Same rates as the canonical flash-2.5 / pro-2.5 / flash-lite-2.5 rows.
    {
        "provider_id": "gemini",
        "model_id": "gemini-2.5-flash",
        "effective_from": "2025-09-01",
        "input_per_mtok": 0.30,
        "output_per_mtok": 2.50,
        "cache_read_per_mtok": 0.03,
        "cache_create_per_mtok": 0.0,
        "notes": "Gemini 2.5 Flash — raw-id alias of flash-2.5",
    },
    {
        "provider_id": "gemini",
        "model_id": "gemini-2.5-pro",
        "effective_from": "2025-09-01",
        "input_per_mtok": 1.25,
        "output_per_mtok": 10.00,
        "cache_read_per_mtok": 0.125,
        "cache_create_per_mtok": 0.0,
        "notes": "Gemini 2.5 Pro — raw-id alias of pro-2.5",
    },
    {
        "provider_id": "gemini",
        "model_id": "gemini-2.5-flash-lite",
        "effective_from": "2025-09-01",
        "input_per_mtok": 0.10,
        "output_per_mtok": 0.40,
        "cache_read_per_mtok": 0.01,
        "cache_create_per_mtok": 0.0,
        "notes": "Gemini 2.5 Flash-Lite — raw-id alias of flash-lite-2.5",
    },
    # Gemini 4 Argon (https://ai.google.dev/gemini-api/docs/pricing, checked
    # 2026-10-15). No >200K tier. The launch price is a 50% promo through
    # 2026-11-30; the list price applies from 2026-12-01. Both the Gemini and
    # the Antigravity normalizers canonicalise the `gemini-4-argon*` family
    # (the raw id carries a "-trial" suffix) to this id. The `gemini` rows serve
    # the Gemini/Hermes pipeline; the `antigravity` rows are for the separate
    # Antigravity extractor (Hermes never emits that provider). The promo row's
    # effective_from is the earliest date we have seen it, not a confirmed launch.
    {
        "provider_id": "gemini",
        "model_id": "gemini-4-argon",
        "effective_from": "2026-10-01",
        "input_per_mtok": 2.00,
        "output_per_mtok": 10.00,
        "cache_read_per_mtok": 0.10,
        "cache_create_per_mtok": 0.0,
        "notes": "Gemini 4 Argon, promo price through 2026-11-30",
    },
    {
        "provider_id": "gemini",
        "model_id": "gemini-4-argon",
        "effective_from": "2026-12-01",
        "input_per_mtok": 4.00,
        "output_per_mtok": 20.00,
        "cache_read_per_mtok": 0.20,
        "cache_create_per_mtok": 0.0,
        "notes": "Gemini 4 Argon, list price from 2026-12-01",
    },
    {
        "provider_id": "antigravity",
        "model_id": "gemini-4-argon",
        "effective_from": "2026-10-01",
        "input_per_mtok": 2.00,
        "output_per_mtok": 10.00,
        "cache_read_per_mtok": 0.10,
        "cache_create_per_mtok": 0.0,
        "notes": "Antigravity Gemini 4 Argon, promo price through 2026-11-30",
    },
    {
        "provider_id": "antigravity",
        "model_id": "gemini-4-argon",
        "effective_from": "2026-12-01",
        "input_per_mtok": 4.00,
        "output_per_mtok": 20.00,
        "cache_read_per_mtok": 0.20,
        "cache_create_per_mtok": 0.0,
        "notes": "Antigravity Gemini 4 Argon, list price from 2026-12-01",
    },
    # Gemini 4 Hydrogen (https://aistudio.google.com/docs/pricing, checked
    # 2026-11-18). Flat pricing across its 1M context window (no >200K tier).
    # Both `gemini` (Gemini CLI / Hermes) and `antigravity` rows are seeded.
    {
        "provider_id": "gemini",
        "model_id": "gemini-4-hydrogen",
        "effective_from": "2026-10-01",
        "input_per_mtok": 1.50,
        "output_per_mtok": 7.50,
        "cache_read_per_mtok": 0.075,
        "cache_create_per_mtok": 0.0,
        "notes": "Gemini 4 Hydrogen",
    },
    {
        "provider_id": "antigravity",
        "model_id": "gemini-4-hydrogen",
        "effective_from": "2026-10-01",
        "input_per_mtok": 1.50,
        "output_per_mtok": 7.50,
        "cache_read_per_mtok": 0.075,
        "cache_create_per_mtok": 0.0,
        "notes": "Antigravity Gemini 4 Hydrogen",
    },
    # Gemini 4 Carbon (https://aistudio.google.com/docs/pricing, checked
    # 2026-11-18). Introductory promo pricing ($2/$10/$0.10) through 2026-11-30;
    # standard list pricing ($4/$20/$0.20) from 2026-12-01.
    {
        "provider_id": "gemini",
        "model_id": "gemini-4-carbon",
        "effective_from": "2026-10-01",
        "input_per_mtok": 2.00,
        "output_per_mtok": 10.00,
        "cache_read_per_mtok": 0.10,
        "cache_create_per_mtok": 0.0,
        "notes": "Gemini 4 Carbon, promo price through 2026-11-30",
    },
    {
        "provider_id": "gemini",
        "model_id": "gemini-4-carbon",
        "effective_from": "2026-12-01",
        "input_per_mtok": 4.00,
        "output_per_mtok": 20.00,
        "cache_read_per_mtok": 0.20,
        "cache_create_per_mtok": 0.0,
        "notes": "Gemini 4 Carbon, list price from 2026-12-01",
    },
    {
        "provider_id": "antigravity",
        "model_id": "gemini-4-carbon",
        "effective_from": "2026-10-01",
        "input_per_mtok": 2.00,
        "output_per_mtok": 10.00,
        "cache_read_per_mtok": 0.10,
        "cache_create_per_mtok": 0.0,
        "notes": "Antigravity Gemini 4 Carbon, promo price through 2026-11-30",
    },
    {
        "provider_id": "antigravity",
        "model_id": "gemini-4-carbon",
        "effective_from": "2026-12-01",
        "input_per_mtok": 4.00,
        "output_per_mtok": 20.00,
        "cache_read_per_mtok": 0.20,
        "cache_create_per_mtok": 0.0,
        "notes": "Antigravity Gemini 4 Carbon, list price from 2026-12-01",
    },
    # Gemini 4 Neon (https://aistudio.google.com/docs/pricing, checked
    # 2026-11-18). Flat pricing across its 1M context window (no >200K tier).
    {
        "provider_id": "gemini",
        "model_id": "gemini-4-neon",
        "effective_from": "2026-10-01",
        "input_per_mtok": 3.00,
        "output_per_mtok": 15.00,
        "cache_read_per_mtok": 0.15,
        "cache_create_per_mtok": 0.0,
        "notes": "Gemini 4 Neon",
    },
    {
        "provider_id": "antigravity",
        "model_id": "gemini-4-neon",
        "effective_from": "2026-10-01",
        "input_per_mtok": 3.00,
        "output_per_mtok": 15.00,
        "cache_read_per_mtok": 0.15,
        "cache_create_per_mtok": 0.0,
        "notes": "Antigravity Gemini 4 Neon",
    },
    # Gemini Helium (https://aistudio.google.com/docs/pricing, checked
    # 2026-12-21; GA 2026-12-18). Same rates as Hydrogen. Google's page spells the
    # id `gemini-helium`; it normalizes to `gemini-4-helium`. Flat pricing, no >200K tier, no promo; the page
    # lists implicit caching only. effective_from is backdated to the start of
    # the month (like the rows above), not a confirmed launch date.
    {
        "provider_id": "gemini",
        "model_id": "gemini-4-helium",
        "effective_from": "2026-12-01",
        "input_per_mtok": 1.50,
        "output_per_mtok": 7.50,
        "cache_read_per_mtok": 0.075,
        "cache_create_per_mtok": 0.0,
        "notes": "Gemini Helium",
    },
    {
        "provider_id": "antigravity",
        "model_id": "gemini-4-helium",
        "effective_from": "2026-12-01",
        "input_per_mtok": 1.50,
        "output_per_mtok": 7.50,
        "cache_read_per_mtok": 0.075,
        "cache_create_per_mtok": 0.0,
        "notes": "Antigravity Gemini Helium",
    },
    # Gemini 4 cache writes from 2027-01-12 (https://aistudio.google.com/docs/pricing
    # and /docs/caching#gemini-4-caching-pricing-changes, checked 2026-12-21):
    # cache writes cost 1.25x the service tier's base input rate with a default
    # minimum 5-minute TTL; cache reads remain 0.05x (95% discount). Applies to
    # all Gemini 4 models including Gemini Helium. Gemini 4 Argon is absent from
    # Google's pricing page and is left untouched. Hermes and OTEL can emit
    # tokens_cache_create for `gemini`; Gemini CLI and Antigravity currently emit 0.
    {
        "provider_id": "gemini",
        "model_id": "gemini-4-hydrogen",
        "effective_from": "2027-01-12",
        "input_per_mtok": 1.50,
        "output_per_mtok": 7.50,
        "cache_read_per_mtok": 0.075,
        "cache_create_per_mtok": 1.875,
        "notes": "Gemini 4 Hydrogen, 1.25x cache writes from 2027-01-12",
    },
    {
        "provider_id": "antigravity",
        "model_id": "gemini-4-hydrogen",
        "effective_from": "2027-01-12",
        "input_per_mtok": 1.50,
        "output_per_mtok": 7.50,
        "cache_read_per_mtok": 0.075,
        "cache_create_per_mtok": 1.875,
        "notes": "Antigravity Gemini 4 Hydrogen, 1.25x cache writes from 2027-01-12",
    },
    {
        "provider_id": "gemini",
        "model_id": "gemini-4-carbon",
        "effective_from": "2027-01-12",
        "input_per_mtok": 4.00,
        "output_per_mtok": 20.00,
        "cache_read_per_mtok": 0.20,
        "cache_create_per_mtok": 5.00,
        "notes": "Gemini 4 Carbon, 1.25x cache writes from 2027-01-12",
    },
    {
        "provider_id": "antigravity",
        "model_id": "gemini-4-carbon",
        "effective_from": "2027-01-12",
        "input_per_mtok": 4.00,
        "output_per_mtok": 20.00,
        "cache_read_per_mtok": 0.20,
        "cache_create_per_mtok": 5.00,
        "notes": "Antigravity Gemini 4 Carbon, 1.25x cache writes from 2027-01-12",
    },
    {
        "provider_id": "gemini",
        "model_id": "gemini-4-neon",
        "effective_from": "2027-01-12",
        "input_per_mtok": 3.00,
        "output_per_mtok": 15.00,
        "cache_read_per_mtok": 0.15,
        "cache_create_per_mtok": 3.75,
        "notes": "Gemini 4 Neon, 1.25x cache writes from 2027-01-12",
    },
    {
        "provider_id": "antigravity",
        "model_id": "gemini-4-neon",
        "effective_from": "2027-01-12",
        "input_per_mtok": 3.00,
        "output_per_mtok": 15.00,
        "cache_read_per_mtok": 0.15,
        "cache_create_per_mtok": 3.75,
        "notes": "Antigravity Gemini 4 Neon, 1.25x cache writes from 2027-01-12",
    },
    {
        "provider_id": "gemini",
        "model_id": "gemini-4-helium",
        "effective_from": "2027-01-12",
        "input_per_mtok": 1.50,
        "output_per_mtok": 7.50,
        "cache_read_per_mtok": 0.075,
        "cache_create_per_mtok": 1.875,
        "notes": "Gemini Helium, 1.25x cache writes from 2027-01-12",
    },
    {
        "provider_id": "antigravity",
        "model_id": "gemini-4-helium",
        "effective_from": "2027-01-12",
        "input_per_mtok": 1.50,
        "output_per_mtok": 7.50,
        "cache_read_per_mtok": 0.075,
        "cache_create_per_mtok": 1.875,
        "notes": "Antigravity Gemini Helium, 1.25x cache writes from 2027-01-12",
    },
    # OpenCode (cost is on each event already; pricing rows here are fallback only)
    # ── MiniMax ──────────────────────────────────────────────────────────────────
    # Pay-as-you-go API rates (USD/Mtok), used to give Coding-Plan subscription
    # traffic (cost_usd=None on ingest — see _OC_CANONICAL_MAP in
    # scripts/sidecar_pkg/event_extractors/opencode.py) a notional "what this
    # would have cost on the API" figure, the same way Anthropic subscription
    # usage gets priced against Claude API rates above.
    # M3.1-Flash has no published tier split (the pricing page lists it flat,
    # outside the Standard/Priority tabs that carry M3's context-length tiers),
    # so one row covers every call length.
    # Keyed on the canonical "MiniMax-M3.1-Flash" id; the lowercase
    # "minimax-m3.1-flash" spelling OpenCode reports resolves through the
    # cost_calculator's case-insensitive fallback (same path as "minimax-m3"
    # -> "MiniMax-M3"). The "-free" spellings stay deliberately unpriced —
    # the cost calculator skips its segment-trim fallback for free-tier ids,
    # so neither casing can reach this row (see the Data Health
    # `unpriced_models` check, which excludes them for the same reason).
    #
    # MiniMax Code (the app, not the API) reports the same model from its own
    # runtime ledger, as `minimax/MiniMax-M3.1-Flash` — and that ledger
    # records no free/paid flag at all: its usage rows carry cost 0.0
    # (because the M Plan is a subscription) and their model column is NULL,
    # while the only model string anywhere is the session's
    # `effectiveModel`. So the free/paid distinction the "-free" spellings
    # encode is missing from the source, not from this table: MiniMax Code
    # traffic resolves here and is reported as an API-equivalent notional
    # cost, the same convention the OpenCode Coding Plan uses above. Were the
    # runtime ever to emit a "-free" id, the cost calculator's free-tier
    # guard would price it at $0 without a change here. See
    # docs/collection_logic.md → "MiniMax Code pricing: no free/paid signal".
    {
        "provider_id": "minimax",
        "model_id": "MiniMax-M3.1-Flash",
        "effective_from": "2026-10-19",
        "input_per_mtok": 0.15,
        "output_per_mtok": 0.60,
        "cache_read_per_mtok": 0.015,
        "cache_create_per_mtok": 0.0,
        "notes": "MiniMax M3.1 Flash, released 2026-10-19. Rates per "
        "https://platform.minimax.io/docs/pricing/overview (checked 2026-10-20). "
        "Flat rate — no Standard/Priority tier split and no context-length tier "
        "published for this model. No cache-write rate is published, so "
        "cache_create stays 0.0 (same as M3).",
    },
    # M3 has an undocumented >512k-input pricing cliff ($0.60/$2.40, cache read
    # $0.12) that this schema doesn't model per-event — fine at the token
    # volumes seen so far (well under 512k), but a >512k call will undercount.
    {
        "provider_id": "minimax",
        "model_id": "MiniMax-M3",
        "effective_from": "2026-06-01",
        "input_per_mtok": 0.30,
        "output_per_mtok": 1.20,
        "cache_read_per_mtok": 0.06,
        "cache_create_per_mtok": 0.0,
        "notes": "MiniMax M3, standard tier ≤512k input. High confidence — "
        "OpenRouter and independent aggregators agree.",
    },
    {
        "provider_id": "minimax",
        "model_id": "MiniMax-M2.7",
        "effective_from": "2026-06-01",
        "input_per_mtok": 0.30,
        "output_per_mtok": 1.20,
        "cache_read_per_mtok": 0.06,
        "cache_create_per_mtok": 0.375,
        "notes": "MiniMax M2.7. Medium confidence — not observed in our own "
        "event data yet; verify against platform.minimax.io before relying on it.",
    },
    {
        "provider_id": "minimax",
        "model_id": "MiniMax-M2.5",
        "effective_from": "2026-06-01",
        "input_per_mtok": 0.30,
        "output_per_mtok": 1.20,
        "cache_read_per_mtok": 0.03,
        "cache_create_per_mtok": 0.375,
        "notes": "MiniMax M2.5 (legacy). Medium confidence — one source instead "
        "quotes $0.27/$0.95; verify against platform.minimax.io before relying on it.",
    },
    {
        "provider_id": "minimax",
        "model_id": "MiniMax-M2",
        "effective_from": "2026-06-01",
        "input_per_mtok": 0.255,
        "output_per_mtok": 1.02,
        "cache_read_per_mtok": 0.03,
        "cache_create_per_mtok": 0.375,
        "notes": "MiniMax M2 (legacy). Low confidence — single third-party source, "
        "not cross-checked; verify against platform.minimax.io before relying on it.",
    },
    # ── Kimi Coding ──────────────────────────────────────────────────────────────
    # Notional "what this would have cost on the Moonshot API" figures for Kimi
    # For Coding subscription traffic (cost_usd=None on ingest — see
    # _OC_CANONICAL_MAP in scripts/sidecar_pkg/event_extractors/opencode.py),
    # the same pattern as MiniMax above. Rates per 1M tokens from
    # https://platform.kimi.ai/docs/pricing/chat (verified 2026-09-18).
    # Cache-create pricing is not published -> 0.0.
    {
        "provider_id": "kimi_coding",
        "model_id": "kimi-for-coding",
        "effective_from": "2026-09-18",
        "input_per_mtok": 0.95,
        "output_per_mtok": 4.00,
        "cache_read_per_mtok": 0.19,
        "cache_create_per_mtok": 0.0,
        "notes": "Alias for the coding-plan default model (currently the 2.8 "
        "preview) — kimi-k2.7-code rates used until 2.8 pricing is published.",
    },
    {
        "provider_id": "kimi_coding",
        "model_id": "kimi-2.8-preview",
        "effective_from": "2026-09-18",
        "input_per_mtok": 0.95,
        "output_per_mtok": 4.00,
        "cache_read_per_mtok": 0.19,
        "cache_create_per_mtok": 0.0,
        "notes": "Kimi 2.8 preview — proxy kimi-k2.7-code rates until official "
        "2.8 pricing is published. Low confidence.",
    },
    {
        "provider_id": "kimi_coding",
        "model_id": "k2.7-code",
        "effective_from": "2026-09-18",
        "input_per_mtok": 0.95,
        "output_per_mtok": 4.00,
        "cache_read_per_mtok": 0.19,
        "cache_create_per_mtok": 0.0,
        "notes": "kimi-k2.7-code official rates (platform.kimi.ai).",
    },
    {
        "provider_id": "kimi_coding",
        "model_id": "k2.7-code-highspeed",
        "effective_from": "2026-09-18",
        "input_per_mtok": 1.90,
        "output_per_mtok": 8.00,
        "cache_read_per_mtok": 0.38,
        "cache_create_per_mtok": 0.0,
        "notes": "kimi-k2.7-code-highspeed official rates (platform.kimi.ai).",
    },
    {
        "provider_id": "kimi_coding",
        "model_id": "k2.6",
        "effective_from": "2026-09-18",
        "input_per_mtok": 0.95,
        "output_per_mtok": 4.00,
        "cache_read_per_mtok": 0.16,
        "cache_create_per_mtok": 0.0,
        "notes": "kimi-k2.6 official rates (legacy).",
    },
    {
        "provider_id": "kimi_coding",
        "model_id": "k3-256k",
        "effective_from": "2026-09-18",
        "input_per_mtok": 3.00,
        "output_per_mtok": 15.00,
        "cache_read_per_mtok": 0.30,
        "cache_create_per_mtok": 0.0,
        "notes": "Kimi K3 rates (platform.kimi.ai/docs/pricing/chat); observed as "
        "the kimi-code-plan-global backend modelID in OpenCode events.",
    },
    # ── Antigravity ──────────────────────────────────────────────────────────────
    # Gemini models (standard tier — mirrors existing gemini pro-3.1-preview /
    # flash-3-preview / flash-lite-3.1 values).  Priority-tier is not modeled.
    {
        "provider_id": "antigravity",
        "model_id": "pro-3",
        "effective_from": "2025-09-01",
        "input_per_mtok": 2.00,
        "output_per_mtok": 12.00,
        "cache_read_per_mtok": 0.20,
        "cache_create_per_mtok": 0.0,
        "notes": "Antigravity Gemini 3.x Pro (standard tier)",
    },
    {
        "provider_id": "antigravity",
        "model_id": "flash-3",
        "effective_from": "2025-09-01",
        "input_per_mtok": 0.50,
        "output_per_mtok": 3.00,
        "cache_read_per_mtok": 0.05,
        "cache_create_per_mtok": 0.0,
        "notes": "Antigravity Gemini 3.x Flash (standard tier)",
    },
    {
        "provider_id": "antigravity",
        "model_id": "flash-lite-3",
        "effective_from": "2025-09-01",
        "input_per_mtok": 0.25,
        "output_per_mtok": 1.50,
        "cache_read_per_mtok": 0.025,
        "cache_create_per_mtok": 0.0,
        "notes": "Antigravity Gemini 3.x Flash-Lite (standard tier)",
    },
    # Versioned Gemini family buckets — _normalize_ag_model now preserves the
    # minor version from the display name / raw id when it starts with 3.x.
    # Rates per https://ai.google.dev/gemini-api/docs/pricing (paid tier).
    {
        "provider_id": "antigravity",
        "model_id": "flash-3.5",
        "effective_from": "2025-09-01",
        "input_per_mtok": 1.50,
        "output_per_mtok": 9.00,
        "cache_read_per_mtok": 0.15,
        "cache_create_per_mtok": 0.0,
        "notes": "Antigravity Gemini 3.5 Flash (standard tier)",
    },
    {
        "provider_id": "antigravity",
        "model_id": "flash-3.6",
        "effective_from": "2025-09-01",
        "input_per_mtok": 1.50,
        "output_per_mtok": 7.50,
        "cache_read_per_mtok": 0.15,
        "cache_create_per_mtok": 0.0,
        "notes": "Antigravity Gemini 3.6 Flash (standard tier)",
    },
    {
        "provider_id": "antigravity",
        "model_id": "flash-3.7",
        "effective_from": "2025-09-01",
        "input_per_mtok": 0.75,
        "output_per_mtok": 3.75,
        "cache_read_per_mtok": 0.075,
        "cache_create_per_mtok": 0.0,
        "notes": "Antigravity Gemini 3.7 Flash (standard tier)",
    },
    {
        "provider_id": "antigravity",
        "model_id": "flash-3.8",
        "effective_from": "2025-09-01",
        "input_per_mtok": 0.75,
        "output_per_mtok": 3.75,
        "cache_read_per_mtok": 0.075,
        "cache_create_per_mtok": 0.0,
        "notes": "Antigravity Gemini 3.8 Flash (standard tier)",
    },
    {
        "provider_id": "antigravity",
        "model_id": "pro-3.1",
        "effective_from": "2025-09-01",
        "input_per_mtok": 2.00,
        "output_per_mtok": 12.00,
        "cache_read_per_mtok": 0.20,
        "cache_create_per_mtok": 0.0,
        "notes": "Antigravity Gemini 3.1 Pro (standard tier)",
    },
    {
        "provider_id": "antigravity",
        "model_id": "pro",
        "effective_from": "2025-09-01",
        "input_per_mtok": 1.25,
        "output_per_mtok": 10.00,
        "cache_read_per_mtok": 0.125,
        "cache_create_per_mtok": 0.0,
        "notes": "Antigravity Gemini Pro, no version in raw/display "
        "(https://ai.google.dev/gemini-api/docs/pricing)",
    },
    {
        "provider_id": "antigravity",
        "model_id": "flash",
        "effective_from": "2025-09-01",
        "input_per_mtok": 0.30,
        "output_per_mtok": 2.50,
        "cache_read_per_mtok": 0.03,
        "cache_create_per_mtok": 0.0,
        "notes": "Antigravity Gemini Flash, no version in raw/display "
        "(https://ai.google.dev/gemini-api/docs/pricing)",
    },
    {
        "provider_id": "antigravity",
        "model_id": "flash-lite",
        "effective_from": "2025-09-01",
        "input_per_mtok": 0.10,
        "output_per_mtok": 0.40,
        "cache_read_per_mtok": 0.01,
        "cache_create_per_mtok": 0.0,
        "notes": "Antigravity Gemini Flash-Lite, no 3.x signal "
        "(https://ai.google.dev/gemini-api/docs/pricing)",
    },
    {
        "provider_id": "antigravity",
        "model_id": "gemini-default",
        "effective_from": "2025-09-01",
        "input_per_mtok": 1.50,
        "output_per_mtok": 9.00,
        "cache_read_per_mtok": 0.15,
        "cache_create_per_mtok": 0.0,
        "notes": "Antigravity raw gemini-default placeholder with no family in "
        "display name; billed at Gemini 3.5 Flash rates "
        "(https://ai.google.dev/gemini-api/docs/pricing)",
    },
    # Claude models routed through Antigravity (official Claude API pricing).
    {
        "provider_id": "antigravity",
        "model_id": "claude-opus",
        "effective_from": "2025-09-01",
        "input_per_mtok": 5.00,
        "output_per_mtok": 25.00,
        "cache_read_per_mtok": 0.50,
        "cache_create_per_mtok": 6.25,
        "notes": "Antigravity Claude Opus 4.x",
    },
    {
        "provider_id": "antigravity",
        "model_id": "claude-sonnet",
        "effective_from": "2025-09-01",
        "input_per_mtok": 3.00,
        "output_per_mtok": 15.00,
        "cache_read_per_mtok": 0.30,
        "cache_create_per_mtok": 3.75,
        "notes": "Antigravity Claude Sonnet 4.x",
    },
    # ── xAI (Grok) ─────────────────────────────────────────────────────────────
    # Rates per https://docs.x.ai/developers/pricing (identical table at
    # /developers/models), checked 2026-09-26. USD per 1M tokens.
    # - cache_create_per_mtok = input rate: xAI publishes no cache-write
    #   column, and there is no write premium — a cache write is an ordinary
    #   prompt token billed at the input rate (unlike Anthropic's 1.25x
    #   writes). The xai extractor subtracts cache-create tokens from
    #   billable input (event_extractors/xai.py), so leaving this at 0.0
    #   would make those tokens free outright (review note on #350).
    #   Cached *reads* still bill at the cheaper cache_read rate below.
    # - effective_from is backdated to 2025-07-01 (grok-4 launch era) so every
    #   historical xai event finds a row — cost_calculator only applies rows
    #   with effective_from <= ts.date(), and no historical price series exists
    #   (same backdating rationale as the chatgpt/gemini rows above).
    # - The >=200k-prompt long-context tier (2x for all tokens), Batch API -20%,
    #   Priority Processing 2x, and the US regional endpoint 1.1x are NOT
    #   modeled — provider_pricing has no tier/multiplier column (same
    #   limitation as Gemini's >200K pricing). Long prompts undercount.
    # - Seed is a fallback only: EventIngestor prefers sidecar-reported
    #   cost_usd (costUsdTicks) over the computed breakdown. Do not run
    #   scripts/recost_events.py --provider xai — Phase B would overwrite
    #   CLI-reported costs.
    # Documented ids (current pricing page):
    {
        "provider_id": "xai",
        "model_id": "grok-4.7",
        "effective_from": "2025-07-01",
        "input_per_mtok": 2.00,
        "output_per_mtok": 6.00,
        "cache_read_per_mtok": 0.50,
        "cache_create_per_mtok": 2.00,
        "notes": "Grok 4.7, <200k prompt tier (>=200k bills 2x, not modeled)",
    },
    {
        "provider_id": "xai",
        "model_id": "grok-4.6",
        "effective_from": "2025-07-01",
        "input_per_mtok": 2.00,
        "output_per_mtok": 6.00,
        "cache_read_per_mtok": 0.50,
        "cache_create_per_mtok": 2.00,
        "notes": "Grok 4.6, <200k prompt tier (>=200k bills 2x, not modeled)",
    },
    {
        "provider_id": "xai",
        "model_id": "grok-4.5",
        "effective_from": "2025-07-01",
        "input_per_mtok": 2.00,
        "output_per_mtok": 6.00,
        "cache_read_per_mtok": 0.30,
        "cache_create_per_mtok": 2.00,
        "notes": "Grok 4.5, <200k prompt tier (>=200k bills 2x, not modeled)",
    },
    {
        "provider_id": "xai",
        "model_id": "grok-4.3",
        "effective_from": "2025-07-01",
        "input_per_mtok": 1.25,
        "output_per_mtok": 2.50,
        "cache_read_per_mtok": 0.20,
        "cache_create_per_mtok": 1.25,
        "notes": "Grok 4.3, <200k prompt tier (>=200k bills 2x, not modeled)",
    },
    {
        "provider_id": "xai",
        "model_id": "grok-4.20-0309-reasoning",
        "effective_from": "2025-07-01",
        "input_per_mtok": 1.25,
        "output_per_mtok": 2.50,
        "cache_read_per_mtok": 0.20,
        "cache_create_per_mtok": 1.25,
        "notes": "Grok 4.20 0309 reasoning, <200k prompt tier (not modeled)",
    },
    {
        "provider_id": "xai",
        "model_id": "grok-4.20-0309-non-reasoning",
        "effective_from": "2025-07-01",
        "input_per_mtok": 1.25,
        "output_per_mtok": 2.50,
        "cache_read_per_mtok": 0.20,
        "cache_create_per_mtok": 1.25,
        "notes": "Grok 4.20 0309 non-reasoning, <200k prompt tier (not modeled)",
    },
    {
        "provider_id": "xai",
        "model_id": "grok-4.20-multi-agent-0309",
        "effective_from": "2025-07-01",
        "input_per_mtok": 1.25,
        "output_per_mtok": 2.50,
        "cache_read_per_mtok": 0.20,
        "cache_create_per_mtok": 1.25,
        "notes": "Grok 4.20 multi-agent 0309, <200k prompt tier (not modeled)",
    },
    {
        "provider_id": "xai",
        "model_id": "grok-build-0.1",
        "effective_from": "2025-07-01",
        "input_per_mtok": 1.00,
        "output_per_mtok": 2.00,
        "cache_read_per_mtok": 0.20,
        "cache_create_per_mtok": 1.00,
        "notes": "Grok Build 0.1, <200k prompt tier (256k ctx, not modeled)",
    },
    # Observed ids not on the current pricing page.
    {
        "provider_id": "xai",
        "model_id": "grok-build",
        "effective_from": "2025-07-01",
        "input_per_mtok": 1.00,
        "output_per_mtok": 2.00,
        "cache_read_per_mtok": 0.20,
        "cache_create_per_mtok": 1.00,
        "notes": "Grok CLI signals.json primaryModelId; rates inherited from "
        "grok-build-0.1 — not separately published",
    },
    {
        "provider_id": "xai",
        "model_id": "grok-4",
        "effective_from": "2025-07-01",
        "input_per_mtok": 3.00,
        "output_per_mtok": 15.00,
        "cache_read_per_mtok": 0.75,
        "cache_create_per_mtok": 3.00,
        "notes": "Grok 4 (docs.x.ai/docs/models/grok-4-0709, delisted from the "
        "current pricing page)",
    },
    {
        "provider_id": "xai",
        "model_id": "grok-4-fast",
        "effective_from": "2025-07-01",
        "input_per_mtok": 0.20,
        "output_per_mtok": 0.50,
        "cache_read_per_mtok": 0.05,
        "cache_create_per_mtok": 0.20,
        "notes": "Grok 4 Fast (official model page, delisted from the current pricing page)",
    },
    {
        "provider_id": "xai",
        "model_id": "grok-code-fast-1",
        "effective_from": "2025-07-01",
        "input_per_mtok": 0.20,
        "output_per_mtok": 1.50,
        "cache_read_per_mtok": 0.02,
        "cache_create_per_mtok": 0.20,
        "notes": "grok-code-fast-1 — medium confidence, multi-source "
        "(metronome.com/pricing-index/xai-api, aicomp.prygn.com); not on the "
        "current pricing page",
    },
    # Deliberately given no row — no official current rate found, and a proxy
    # rate was rejected in favour of leaving them unseeded (issue #346):
    # - grok-4.1 still bills $0: the version-suffix strip reduces it to the
    #   family "grok", which has no row, and the segment trim can never reach
    #   grok-4 because its dotted minor version isn't a "-" segment.
    # - grok-4-mini does NOT bill $0: segment trim reduces it to grok-4 and
    #   bills at that family rate, logging the calculator's "no pricing row"
    #   warning. Accepted deliberately rather than inventing a mini rate —
    #   pinned by test_xai_grok4_mini_bills_at_grok4_family_rate. The same
    #   fallback applies to any other unseeded grok-4* slug (e.g. grok-4.1-fast,
    #   grok-4.20-beta), which is the calculator's designed trade-off: land on
    #   a sibling rate with a warning instead of silently billing $0.
    # GPT-OSS 120B: no row — cost defaults to 0.
    # ── DeepSeek ──────────────────────────────────────────────────────────────
    # Rates per https://api-docs.deepseek.com/quick_start/pricing, checked
    # 2026-09-26. USD per 1M tokens. Keyed on provider_id="deepseek" — the
    # direct BYOK provider (see collectors/deepseek.py and the extractor's
    # _OC_CANONICAL_MAP "deepseek" entry). OpenCode-routed deepseek models on
    # the Go subscription stay on provider_id="opencode" and are priced by the
    # separate opencode rows at the end of this list.
    # - Base rows hold the OFF-PEAK rates; DeepSeek charges 2x during peak
    #   (01:00-04:00 & 06:00-10:00 UTC, Mon-Fri), so each row carries
    #   rate_schedule="deepseek_peak" with a 2.0 multiplier (source: the
    #   pricing page above, checked 2026-11-09; window in
    #   pricing_schedule.SCHEDULES). The page excludes CN holidays from peak;
    #   no holiday calendar is modelled, so those few weekdays are billed at
    #   the peak rate (a small overcount).
    # - cache_read_per_mtok = the "cache hit" input rate; the "cache miss"
    #   rate is input_per_mtok.
    # - cache_create_per_mtok = input rate: DeepSeek uses implicit caching
    #   with no separate cache-write charge, and its API reports no
    #   cache-creation token field — pricing a hypothetical write at the
    #   miss rate is the conservative choice (xai rationale, #350).
    # - effective_from backdated to 2026-01-01 so reclassified BYOK events
    #   predating this seed still find a row (cost_calculator only applies
    #   rows with effective_from <= ts.date()); no historical price series
    #   exists, same backdating rationale as the xai/chatgpt/gemini rows.
    # - Legacy ids (deepseek-chat, deepseek-reasoner) are deliberately
    #   unseeded — retired from the current pricing page (issue #346
    #   precedent: no official current rate, leave at $0 rather than guess).
    {
        "provider_id": "deepseek",
        "model_id": "deepseek-v4-flash",
        "effective_from": "2026-01-01",
        "input_per_mtok": 0.15,
        "output_per_mtok": 0.60,
        "cache_read_per_mtok": 0.003,
        "cache_create_per_mtok": 0.15,
        "rate_schedule": "deepseek_peak",
        "rate_schedule_multiplier": 2.0,
        "notes": "DeepSeek-V4.1-Flash (legacy name deepseek-v4-flash), off-peak base, 2x peak",
    },
    {
        "provider_id": "deepseek",
        "model_id": "deepseek-flash",
        "effective_from": "2026-01-01",
        "input_per_mtok": 0.15,
        "output_per_mtok": 0.60,
        "cache_read_per_mtok": 0.003,
        "cache_create_per_mtok": 0.15,
        "rate_schedule": "deepseek_peak",
        "rate_schedule_multiplier": 2.0,
        "notes": "DeepSeek-V4.1-Flash (canonical API model name), off-peak base, 2x peak",
    },
    {
        "provider_id": "deepseek",
        "model_id": "deepseek-v4.1-flash",
        "effective_from": "2026-01-01",
        "input_per_mtok": 0.15,
        "output_per_mtok": 0.60,
        "cache_read_per_mtok": 0.003,
        "cache_create_per_mtok": 0.15,
        "rate_schedule": "deepseek_peak",
        "rate_schedule_multiplier": 2.0,
        "notes": "DeepSeek-V4.1-Flash — dotted id the segment-trim fallback "
        "cannot reach, seeded explicitly",
    },
    {
        "provider_id": "deepseek",
        "model_id": "deepseek-v4-pro",
        "effective_from": "2026-01-01",
        "input_per_mtok": 0.66,
        "output_per_mtok": 1.98,
        "cache_read_per_mtok": 0.022,
        "cache_create_per_mtok": 0.66,
        "rate_schedule": "deepseek_peak",
        "rate_schedule_multiplier": 2.0,
        "notes": "DeepSeek-V4-Pro-0813, off-peak base, 2x peak",
    },
    # ── OpenCode-routed DeepSeek / MiniMax / Kimi ─────────────────────────────────────────────
    # OpenCode Zen list prices (https://opencode.ai/v2/docs/console/models,
    # checked 2026-10-15). Go-subscription events frequently arrive with no
    # logged cost, so these give them a notional "what it would have cost" figure
    # (the same idea as the MiniMax/Kimi rows). A cost the event does report still
    # wins. effective_from is backdated like the deepseek rows above.
    {
        "provider_id": "opencode",
        "model_id": "deepseek-v4.1-flash",
        "effective_from": "2026-01-01",
        "input_per_mtok": 0.30,
        "output_per_mtok": 1.20,
        "cache_read_per_mtok": 0.006,
        "cache_create_per_mtok": 0.0,
        "notes": "OpenCode Zen DeepSeek V4.1 Flash — canonical id; deepseek-v4-flash "
        "below is its alias, keep the two rates in sync",
    },
    {
        "provider_id": "opencode",
        "model_id": "deepseek-v4-flash",
        "effective_from": "2026-01-01",
        "input_per_mtok": 0.30,
        "output_per_mtok": 1.20,
        "cache_read_per_mtok": 0.006,
        "cache_create_per_mtok": 0.0,
        "notes": "OpenCode Zen DeepSeek Flash (legacy name of V4.1 Flash) — alias of "
        "deepseek-v4.1-flash above, keep the two rates in sync",
    },
    {
        "provider_id": "opencode",
        "model_id": "deepseek-v4-pro",
        "effective_from": "2026-01-01",
        "input_per_mtok": 1.74,
        "output_per_mtok": 3.48,
        "cache_read_per_mtok": 0.145,
        "cache_create_per_mtok": 0.0,
        "notes": "OpenCode Zen DeepSeek V4 Pro",
    },
    {
        "provider_id": "opencode",
        "model_id": "minimax-m3",
        "effective_from": "2026-01-01",
        "input_per_mtok": 0.30,
        "output_per_mtok": 1.20,
        "cache_read_per_mtok": 0.06,
        "cache_create_per_mtok": 0.0,
        "notes": "OpenCode-routed MiniMax M3 — alias of minimax/MiniMax-M3, "
        "keep the two rates in sync",
    },
    {
        "provider_id": "opencode",
        "model_id": "minimax-m3.1-flash",
        "effective_from": "2026-10-19",
        "input_per_mtok": 0.15,
        "output_per_mtok": 0.60,
        "cache_read_per_mtok": 0.015,
        "cache_create_per_mtok": 0.0,
        "notes": "OpenCode-routed MiniMax M3.1 Flash — alias of "
        "minimax/MiniMax-M3.1-Flash, keep the two rates in sync",
    },
    {
        "provider_id": "opencode",
        "model_id": "kimi-for-coding",
        "effective_from": "2026-01-01",
        "input_per_mtok": 0.95,
        "output_per_mtok": 4.00,
        "cache_read_per_mtok": 0.19,
        "cache_create_per_mtok": 0.0,
        "notes": "OpenCode-routed Kimi For Coding — alias of "
        "kimi_coding/kimi-for-coding, keep the two rates in sync",
    },
    {
        "provider_id": "opencode",
        "model_id": "claude-haiku-4.5",
        "effective_from": "2025-09-01",
        "input_per_mtok": 1.00,
        "output_per_mtok": 5.00,
        "cache_read_per_mtok": 0.10,
        "cache_create_per_mtok": 1.25,
        "cache_create_1h_per_mtok": 2.00,
        "notes": "OpenCode Zen Claude Haiku 4.5 alias",
    },
    # ── Ollama Cloud ──────────────────────────────────────────────────────────
    # Rates per https://ollama.com/pricing, checked 2026-11-09. USD per 1M
    # tokens. Keyed on provider_id="ollama": OpenCode's "ollama-cloud" traffic
    # is retagged to it by the extractor's _OC_CANONICAL_MAP. Ollama bills
    # tokens at each model's rate against the dollar allowance, so a priced
    # event equals what it took from the allowance.
    # - deepseek-v4.1-flash and deepseek-v4-pro are half price off-peak
    #   (outside 12:00-18:00 UTC on weekdays, and all weekend). The base row
    #   holds the standard rate and carries rate_schedule="ollama_offpeak"
    #   with a 0.5 multiplier (source: the pricing page above, checked
    #   2026-11-09; window in pricing_schedule.SCHEDULES).
    # - cache_create_per_mtok = input rate: Ollama reports no cache-write
    #   token field, so a hypothetical write is priced at the input rate
    #   (same rationale as the deepseek rows).
    # - effective_from backdated to 2026-01-01 so existing events find a row
    #   (cost_calculator only applies rows with effective_from <= ts.date());
    #   no historical price series exists (same as the deepseek rows).
    # - Tagged ids ("gemma4:31b") resolve to the untagged row via the
    #   ollama-scoped tag fallback in cost_calculator.resolve_price_row.
    # - web_search events have no token rate and stay unpriced on purpose.
    {
        "provider_id": "ollama",
        "model_id": "beam",
        "effective_from": "2026-01-01",
        "input_per_mtok": 0.125,
        "output_per_mtok": 0.40,
        "cache_read_per_mtok": 0.015,
        "cache_create_per_mtok": 0.125,
        "notes": "Ollama Cloud beam",
    },
    {
        "provider_id": "ollama",
        "model_id": "clef",
        "effective_from": "2026-01-01",
        "input_per_mtok": 0.24,
        "output_per_mtok": 0,
        "cache_read_per_mtok": 0,
        "cache_create_per_mtok": 0.24,
        "notes": "Ollama Cloud clef — pricing page publishes only an input rate; output and cache seeded as 0",
    },
    {
        "provider_id": "ollama",
        "model_id": "deepseek-v4.1-flash",
        "effective_from": "2026-01-01",
        "input_per_mtok": 0.30,
        "output_per_mtok": 1.20,
        "cache_read_per_mtok": 0.006,
        "cache_create_per_mtok": 0.30,
        "rate_schedule": "ollama_offpeak",
        "rate_schedule_multiplier": 0.5,
        "notes": "Ollama Cloud deepseek-v4.1-flash — standard rate, half price off-peak",
    },
    {
        "provider_id": "ollama",
        "model_id": "deepseek-v4-pro",
        "effective_from": "2026-01-01",
        "input_per_mtok": 1.32,
        "output_per_mtok": 3.96,
        "cache_read_per_mtok": 0.044,
        "cache_create_per_mtok": 1.32,
        "rate_schedule": "ollama_offpeak",
        "rate_schedule_multiplier": 0.5,
        "notes": "Ollama Cloud deepseek-v4-pro — standard rate, half price off-peak",
    },
    {
        "provider_id": "ollama",
        "model_id": "gemma4",
        "effective_from": "2026-01-01",
        "input_per_mtok": 0.14,
        "output_per_mtok": 0.40,
        "cache_read_per_mtok": 0.05,
        "cache_create_per_mtok": 0.14,
        "notes": "Ollama Cloud gemma4",
    },
    {
        "provider_id": "ollama",
        "model_id": "glm-5.3",
        "effective_from": "2026-01-01",
        "input_per_mtok": 1.40,
        "output_per_mtok": 4.40,
        "cache_read_per_mtok": 0.26,
        "cache_create_per_mtok": 1.40,
        "notes": "Ollama Cloud glm-5.3",
    },
    {
        "provider_id": "ollama",
        "model_id": "glm-5.3-flash",
        "effective_from": "2026-01-01",
        "input_per_mtok": 0.15,
        "output_per_mtok": 0.50,
        "cache_read_per_mtok": 0.03,
        "cache_create_per_mtok": 0.15,
        "notes": "Ollama Cloud glm-5.3-flash",
    },
    {
        "provider_id": "ollama",
        "model_id": "glm-5.2",
        "effective_from": "2026-01-01",
        "input_per_mtok": 1.40,
        "output_per_mtok": 4.40,
        "cache_read_per_mtok": 0.26,
        "cache_create_per_mtok": 1.40,
        "notes": "Ollama Cloud glm-5.2",
    },
    {
        "provider_id": "ollama",
        "model_id": "gpt-oss:120b",
        "effective_from": "2026-01-01",
        "input_per_mtok": 0.15,
        "output_per_mtok": 0.60,
        "cache_read_per_mtok": 0.014,
        "cache_create_per_mtok": 0.15,
        "notes": "Ollama Cloud gpt-oss:120b",
    },
    {
        "provider_id": "ollama",
        "model_id": "gpt-oss:20b",
        "effective_from": "2026-01-01",
        "input_per_mtok": 0.07,
        "output_per_mtok": 0.30,
        "cache_read_per_mtok": 0.035,
        "cache_create_per_mtok": 0.07,
        "notes": "Ollama Cloud gpt-oss:20b",
    },
    {
        "provider_id": "ollama",
        "model_id": "kimi-k3.1-pro",
        "effective_from": "2026-01-01",
        "input_per_mtok": 2.00,
        "output_per_mtok": 10.00,
        "cache_read_per_mtok": 0.20,
        "cache_create_per_mtok": 2.00,
        "notes": "Ollama Cloud kimi-k3.1-pro",
    },
    {
        "provider_id": "ollama",
        "model_id": "kimi-k3",
        "effective_from": "2026-01-01",
        "input_per_mtok": 3.00,
        "output_per_mtok": 15.00,
        "cache_read_per_mtok": 0.30,
        "cache_create_per_mtok": 3.00,
        "notes": "Ollama Cloud kimi-k3",
    },
    {
        "provider_id": "ollama",
        "model_id": "kimi-k2.7-code",
        "effective_from": "2026-01-01",
        "input_per_mtok": 0.95,
        "output_per_mtok": 4.00,
        "cache_read_per_mtok": 0.19,
        "cache_create_per_mtok": 0.95,
        "notes": "Ollama Cloud kimi-k2.7-code",
    },
    {
        "provider_id": "ollama",
        "model_id": "kimi-k2.6",
        "effective_from": "2026-01-01",
        "input_per_mtok": 0.95,
        "output_per_mtok": 4.00,
        "cache_read_per_mtok": 0.16,
        "cache_create_per_mtok": 0.95,
        "notes": "Ollama Cloud kimi-k2.6",
    },
    {
        "provider_id": "ollama",
        "model_id": "mimo-v2.6-flash",
        "effective_from": "2026-01-01",
        "input_per_mtok": 0.14,
        "output_per_mtok": 0.28,
        "cache_read_per_mtok": 0.0028,
        "cache_create_per_mtok": 0.14,
        "notes": "Ollama Cloud mimo-v2.6-flash",
    },
    {
        "provider_id": "ollama",
        "model_id": "mimo-v2.6-pro",
        "effective_from": "2026-01-01",
        "input_per_mtok": 0.435,
        "output_per_mtok": 0.87,
        "cache_read_per_mtok": 0.0036,
        "cache_create_per_mtok": 0.435,
        "notes": "Ollama Cloud mimo-v2.6-pro",
    },
    {
        "provider_id": "ollama",
        "model_id": "minimax-m3.1-flash",
        "effective_from": "2026-01-01",
        "input_per_mtok": 0.15,
        "output_per_mtok": 0.60,
        "cache_read_per_mtok": 0.015,
        "cache_create_per_mtok": 0.15,
        "notes": "Ollama Cloud minimax-m3.1-flash",
    },
    {
        "provider_id": "ollama",
        "model_id": "minimax-m3",
        "effective_from": "2026-01-01",
        "input_per_mtok": 0.60,
        "output_per_mtok": 2.40,
        "cache_read_per_mtok": 0.12,
        "cache_create_per_mtok": 0.60,
        "notes": "Ollama Cloud minimax-m3",
    },
    {
        "provider_id": "ollama",
        "model_id": "mistral-large-4",
        "effective_from": "2026-01-01",
        "input_per_mtok": 0.70,
        "output_per_mtok": 2.10,
        "cache_read_per_mtok": 0.07,
        "cache_create_per_mtok": 0.70,
        "notes": "Ollama Cloud mistral-large-4",
    },
    {
        "provider_id": "ollama",
        "model_id": "muse-spark-open",
        "effective_from": "2026-01-01",
        "input_per_mtok": 1.25,
        "output_per_mtok": 4.25,
        "cache_read_per_mtok": 0.15,
        "cache_create_per_mtok": 1.25,
        "notes": "Ollama Cloud muse-spark-open",
    },
    {
        "provider_id": "ollama",
        "model_id": "nemotron-3-super",
        "effective_from": "2026-01-01",
        "input_per_mtok": 0.015,
        "output_per_mtok": 0.60,
        "cache_read_per_mtok": 0.015,
        "cache_create_per_mtok": 0.015,
        "notes": "Ollama Cloud nemotron-3-super",
    },
    {
        "provider_id": "ollama",
        "model_id": "nemotron-3-ultra",
        "effective_from": "2026-01-01",
        "input_per_mtok": 0.10,
        "output_per_mtok": 3.00,
        "cache_read_per_mtok": 0.10,
        "cache_create_per_mtok": 0.10,
        "notes": "Ollama Cloud nemotron-3-ultra",
    },
]


_SONNET_55_OLD_CACHE_READ = 0.20

_SCHEDULE_COLUMNS = ("rate_schedule", "rate_schedule_multiplier")

# Service-tier multipliers: (provider_id, model_id) -> (fast, batch) as a factor
# of the standard rate; None = the provider publishes no such tier for the model
# (the event bills standard and Data Health `unpriced_tier_events` reports it).
# Kept apart from PRICING_SEED so one table covers every dated row of a model.
# A model absent here has not been checked, which is the same as None.
#
# OpenAI: developers.openai.com/api/docs/pricing, Fast and Batch tables checked
# 2026-12-15 — every listed cell (short and >272K context, cached input, cache
# writes, output) is exactly the factor below times its Standard cell, so one
# factor per model is exact. Fast is 2x except gpt-5.5 (2.5x); the pro models and
# gpt-5.4-nano list no Fast tier, gpt-5.3-codex no Batch tier. Fast >272K is not
# listed for gpt-5.5 / gpt-5.4: the same factor is applied there (unverified).
# Anthropic: platform.claude.com/docs/en/about-claude/pricing (same date). Fast
# mode is 2x Fable 5.2, Opus 5.5 and Opus 5 (the unversioned `opus` row prices
# Opus 5; it also meets Opus 4.x events, whose research-preview fast mode was
# billed higher, so those are understated, not 1x). Fast mode applies across the
# whole context window and is unavailable with Batch. Batch is 0.5x on every
# model listed, Haiku 5.5's long-prompt tier included.
_TIER_MULTIPLIERS: dict[tuple[str, str], tuple[float | None, float | None]] = {
    **{
        ("chatgpt", model): (2.0, 0.5)
        for model in (
            "gpt-6.3-astra",
            "gpt-6.2-astra",
            "gpt-6.2-sol",
            "gpt-6.1-sol",
            "gpt-6.1-terra",
            "gpt-6-astra",
            "gpt-6-sol",
            "gpt-6-luna",
            "gpt-5.6-sol",
            "gpt-5.6-terra",
            "gpt-5.6-luna",
            "gpt-5.4",
            "gpt-5.4-mini",
        )
    },
    ("chatgpt", "gpt-5.5"): (2.5, 0.5),
    ("chatgpt", "gpt-5.5-pro"): (None, 0.5),
    ("chatgpt", "gpt-5.4-pro"): (None, 0.5),
    ("chatgpt", "gpt-5.4-nano"): (None, 0.5),
    ("chatgpt", "gpt-5.3-codex"): (2.0, None),
    ("anthropic", "fable-5.2"): (2.0, 0.5),
    ("anthropic", "opus-5.5"): (2.0, 0.5),
    ("anthropic", "opus"): (2.0, 0.5),
    ("anthropic", "sonnet-5"): (None, 0.5),
    ("anthropic", "sonnet-5.5"): (None, 0.5),
    ("anthropic", "sonnet"): (None, 0.5),
    ("anthropic", "haiku-5.5"): (None, 0.5),
    ("anthropic", "haiku"): (None, 0.5),
}

_LONG_TIER_COLUMNS = (
    "long_prompt_threshold_tokens",
    "long_input_per_mtok",
    "long_output_per_mtok",
    "long_cache_read_per_mtok",
    "long_cache_create_per_mtok",
    "long_cache_create_1h_per_mtok",
)


def seed_pricing_table(session: Session) -> list[tuple[str, str]]:
    """Insert any seed rows missing from provider_pricing.

    Returns the (provider_id, model_id) pairs newly inserted.

    Seed rule: a real price change is a NEW row with a new `effective_from`; an
    in-place edit of an existing row (the backfills below) is only for a seed
    mistake. Cost resolution picks the row in effect at each event's own date,
    so a new row never reaches older events. The Data Health
    `stale_priced_models` fix refreshes stored estimates against that table, so
    an in-place edit made for a real price change would rewrite history there.
    """
    inserted_pairs: list[tuple[str, str]] = []
    for row in PRICING_SEED:
        exists = session.exec(
            select(ProviderPricing).where(
                ProviderPricing.provider_id == row["provider_id"],
                ProviderPricing.model_id == row["model_id"],
                ProviderPricing.effective_from == date.fromisoformat(row["effective_from"]),
            )
        ).first()
        if exists:
            # cache_create_1h_per_mtok postdates the original seed rows (added
            # when Runway started splitting cache writes by TTL), and
            # cache_create_per_mtok was omitted for chatgpt rows before the
            # gpt-5.6/gpt-6 cache-write rate was discovered (issue #369).
            # Neither is a real-world price change, so backfill each onto the
            # already-seeded row in place rather than versioning a new
            # effective_from row — but only when the column is still at its
            # default, so a rate a user tuned by hand is never clobbered.
            seed_1h = row.get("cache_create_1h_per_mtok", 0.0)
            if exists.cache_create_1h_per_mtok == 0.0 and seed_1h:
                exists.cache_create_1h_per_mtok = seed_1h
                session.add(exists)
            if (
                row["provider_id"] == "anthropic"
                and row["model_id"] == "sonnet-5.5"
                and exists.cache_read_per_mtok == _SONNET_55_OLD_CACHE_READ
            ):
                # Sonnet 5.5 was first seeded with Sonnet 5's 0.20 cache-read
                # rate; the list price is 0.05x input. Fix it in place, but only
                # while it still holds that old value (any other value is left
                # alone); idempotent, so re-running on every startup is a no-op.
                exists.cache_read_per_mtok = row["cache_read_per_mtok"]
                session.add(exists)
            # Long-prompt tier postdates the haiku-5.5 row: backfill it in
            # place, only while every tier column is still NULL.
            if row.get("long_prompt_threshold_tokens") is not None and all(
                getattr(exists, name) is None for name in _LONG_TIER_COLUMNS
            ):
                for name in _LONG_TIER_COLUMNS:
                    setattr(exists, name, row[name])
                session.add(exists)
            # Time-of-day schedule postdates these rows: backfill it in place,
            # only while the row has none (a hand-set schedule is kept).
            if row.get("rate_schedule") and exists.rate_schedule is None:
                for name in _SCHEDULE_COLUMNS:
                    setattr(exists, name, row.get(name))
                session.add(exists)
            # Service-tier multipliers postdate these rows: backfill each in
            # place only while it is still NULL (a hand-set value is kept).
            fast, batch = _TIER_MULTIPLIERS.get((row["provider_id"], row["model_id"]), (None, None))
            if exists.fast_multiplier is None and fast is not None:
                exists.fast_multiplier = fast
                session.add(exists)
            if exists.batch_multiplier is None and batch is not None:
                exists.batch_multiplier = batch
                session.add(exists)
            seed_create = row.get("cache_create_per_mtok", 0.0)
            if exists.cache_create_per_mtok == 0.0 and seed_create:
                exists.cache_create_per_mtok = seed_create
                session.add(exists)
            continue
        fast, batch = _TIER_MULTIPLIERS.get((row["provider_id"], row["model_id"]), (None, None))
        session.add(
            ProviderPricing(
                provider_id=row["provider_id"],
                model_id=row["model_id"],
                effective_from=date.fromisoformat(row["effective_from"]),
                input_per_mtok=row["input_per_mtok"],
                output_per_mtok=row["output_per_mtok"],
                cache_read_per_mtok=row["cache_read_per_mtok"],
                cache_create_per_mtok=row["cache_create_per_mtok"],
                cache_create_1h_per_mtok=row.get("cache_create_1h_per_mtok", 0.0),
                **{name: row.get(name) for name in _LONG_TIER_COLUMNS},
                **{name: row.get(name) for name in _SCHEDULE_COLUMNS},
                fast_multiplier=fast,
                batch_multiplier=batch,
                notes=row.get("notes"),
            )
        )
        inserted_pairs.append((row["provider_id"], row["model_id"]))
    session.commit()
    return inserted_pairs
