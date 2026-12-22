"""Pricing seed rows for opencode, moved verbatim from pricing_seed. A new row in an existing run also needs its count in pricing_seed._RUNS."""

ROWS: list[dict] = [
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
]
