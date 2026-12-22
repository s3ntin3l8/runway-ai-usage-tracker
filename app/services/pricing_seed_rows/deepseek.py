"""Pricing seed rows for deepseek, moved verbatim from pricing_seed. A new row in an existing run also needs its count in pricing_seed._RUNS."""

ROWS: list[dict] = [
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
]
