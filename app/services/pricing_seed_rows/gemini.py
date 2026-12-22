"""Pricing seed rows for gemini, moved verbatim from pricing_seed. A new row in an existing run also needs its count in pricing_seed._RUNS."""

ROWS: list[dict] = [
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
    # Gemini 4 cache writes from 2027-01-12 (https://aistudio.google.com/docs/pricing
    # and /docs/caching#gemini-4-caching-pricing-changes, checked 2026-12-21):
    # cache writes cost 1.25x the service tier's base input rate with a default
    # minimum 5-minute TTL; cache reads remain 0.05x (95% discount). Applies to
    # all Gemini 4 models including Gemini Helium. Gemini 4 Argon is absent from
    # Google's pricing page and is left untouched. Only Hermes emits
    # tokens_cache_create for `gemini`; Gemini CLI and Antigravity emit 0.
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
        "provider_id": "gemini",
        "model_id": "gemini-4-helium",
        "effective_from": "2027-01-12",
        "input_per_mtok": 1.50,
        "output_per_mtok": 7.50,
        "cache_read_per_mtok": 0.075,
        "cache_create_per_mtok": 1.875,
        "notes": "Gemini Helium, 1.25x cache writes from 2027-01-12",
    },
]
