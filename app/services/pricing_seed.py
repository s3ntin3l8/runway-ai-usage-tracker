"""Seed provider_pricing with current public rates.

Add new rows (don't modify existing) when prices change — the
effective_from column is the natural version key. The rows live in
``pricing_seed_rows/<provider>.py``; extending an existing run also
needs that run's count in ``_RUNS`` or import raises.
"""

from datetime import date

from sqlmodel import Session, select

from app.models.db import ProviderPricing
from app.services.pricing_seed_rows import (
    anthropic,
    antigravity,
    chatgpt,
    deepseek,
    gemini,
    kimi_coding,
    minimax,
    ollama,
    opencode,
    xai,
)

# Gemini and antigravity rows are interleaved in the original list, so one
# block per provider would reorder them. _RUNS is that original order.
_ROWS: dict[str, list[dict]] = {
    "anthropic": anthropic.ROWS,
    "chatgpt": chatgpt.ROWS,
    "gemini": gemini.ROWS,
    "antigravity": antigravity.ROWS,
    "minimax": minimax.ROWS,
    "kimi_coding": kimi_coding.ROWS,
    "xai": xai.ROWS,
    "deepseek": deepseek.ROWS,
    "opencode": opencode.ROWS,
    "ollama": ollama.ROWS,
}

_RUNS: tuple[tuple[str, int], ...] = (
    ("anthropic", 13),
    ("chatgpt", 31),
    ("gemini", 17),
    ("antigravity", 2),
    ("gemini", 1),
    ("antigravity", 1),
    ("gemini", 2),
    ("antigravity", 2),
    ("gemini", 1),
    ("antigravity", 1),
    ("gemini", 1),
    ("antigravity", 1),
    ("gemini", 1),
    ("antigravity", 1),
    ("gemini", 1),
    ("antigravity", 1),
    ("gemini", 1),
    ("antigravity", 1),
    ("gemini", 1),
    ("antigravity", 1),
    ("minimax", 6),
    ("kimi_coding", 6),
    ("antigravity", 14),
    ("xai", 70),
    ("deepseek", 4),
    ("opencode", 7),
    ("ollama", 22),
)


def _assemble_pricing_seed() -> list[dict]:
    """Concatenate per-provider rows back into the original order."""
    cursor = dict.fromkeys(_ROWS, 0)
    assembled: list[dict] = []
    for provider, count in _RUNS:
        start = cursor[provider]
        chunk = _ROWS[provider][start : start + count]
        if len(chunk) != count:
            raise RuntimeError(f"pricing seed short run for {provider}")
        assembled.extend(chunk)
        cursor[provider] = start + count
    leftover = [name for name, got in _ROWS.items() if cursor[name] != len(got)]
    if leftover:
        raise RuntimeError(f"pricing seed rows left over: {leftover}")
    return assembled


PRICING_SEED: list[dict] = _assemble_pricing_seed()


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
# Anthropic: platform.claude.com/docs/en/about-claude/pricing (2026-12-22). Fast
# mode is 2x Fable 5.2, Opus 5.6, Opus 5.5 and Opus 5 (the unversioned `opus`
# row prices Opus 5; it also meets Opus 4.x events, whose research-preview fast
# mode was billed higher, so those are understated, not 1x). Fast mode applies
# across the whole context window and is unavailable with Batch. Batch is 0.5x
# on every model listed, Haiku 5.5's long-prompt tier included.
_TIER_MULTIPLIERS: dict[tuple[str, str], tuple[float | None, float | None]] = {
    **chatgpt.TIER_MULTIPLIERS,
    **anthropic.TIER_MULTIPLIERS,
    **xai.TIER_MULTIPLIERS,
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
                    setattr(exists, name, row.get(name))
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
