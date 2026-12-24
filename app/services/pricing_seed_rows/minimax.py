"""Pricing seed rows for minimax, moved verbatim from pricing_seed. A new row in an existing run also needs its count in pricing_seed._RUNS."""

ROWS: list[dict] = [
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
    # MiniMax resells DeepSeek under its own bare id. Same rates and peak window
    # as the direct `deepseek` rows, but keyed on provider_id="minimax" because
    # pricing lookup is per provider.
    {
        "provider_id": "minimax",
        "model_id": "DeepSeek-Flash",
        "effective_from": "2026-01-01",
        "input_per_mtok": 0.15,
        "output_per_mtok": 0.60,
        "cache_read_per_mtok": 0.003,
        "cache_create_per_mtok": 0.15,
        "rate_schedule": "deepseek_peak",
        "rate_schedule_multiplier": 2.0,
        "notes": "DeepSeek-V4.1-Flash served by MiniMax, off-peak base, 2x peak. Rates "
        "per https://platform.minimax.io/docs/pricing/overview (checked 2026-12-24). "
        "No cache-write rate is published, so cache_create uses the input rate "
        "(same as the direct deepseek rows). Backdated so stored events find a row.",
    },
]
