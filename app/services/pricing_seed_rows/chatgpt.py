"""Pricing seed rows for chatgpt, moved verbatim from pricing_seed. A new row in an existing run also needs its count in pricing_seed._RUNS."""

ROWS: list[dict] = [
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
]

TIER_MULTIPLIERS: dict[tuple[str, str], tuple[float | None, float | None]] = {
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
}
