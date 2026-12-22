"""Pricing seed rows for anthropic, moved verbatim from pricing_seed. A new row in an existing run also needs its count in pricing_seed._RUNS."""

ROWS: list[dict] = [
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
        "model_id": "opus-5.6",
        "effective_from": "2026-01-01",
        "input_per_mtok": 4.00,
        "output_per_mtok": 20.00,
        "cache_read_per_mtok": 0.20,  # 0.05x input
        "cache_create_per_mtok": 5.00,  # 5m TTL writes: 1.25x input
        "cache_create_1h_per_mtok": 8.00,  # 1h TTL writes: 2x input
        "notes": "Opus 5.6 — same rates as Opus 5.5",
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
        "model_id": "sonnet-5.6",
        "effective_from": "2026-01-01",
        "input_per_mtok": 2.00,
        "output_per_mtok": 10.00,
        "cache_read_per_mtok": 0.10,  # 0.05x input
        "cache_create_per_mtok": 2.50,  # 5m TTL writes: 1.25x input
        "cache_create_1h_per_mtok": 4.00,  # 1h TTL writes: 2x input
        "notes": "Sonnet 5.6 — same rates as Sonnet 5.5",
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
]

TIER_MULTIPLIERS: dict[tuple[str, str], tuple[float | None, float | None]] = {
    ("anthropic", "fable-5.2"): (2.0, 0.5),
    ("anthropic", "opus-5.5"): (2.0, 0.5),
    ("anthropic", "opus-5.6"): (2.0, 0.5),
    ("anthropic", "opus"): (2.0, 0.5),
    ("anthropic", "sonnet-5"): (None, 0.5),
    ("anthropic", "sonnet-5.5"): (None, 0.5),
    ("anthropic", "sonnet-5.6"): (None, 0.5),
    ("anthropic", "sonnet"): (None, 0.5),
    ("anthropic", "haiku-5.5"): (None, 0.5),
    ("anthropic", "haiku"): (None, 0.5),
}
