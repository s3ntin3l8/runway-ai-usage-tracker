"""Unit tests for the Antigravity event extractor."""

import sqlite3
from datetime import UTC, datetime

import pytest

from scripts.sidecar_pkg.event_extractors.antigravity import (
    _extract_ag_effort,
    _normalize_ag_model,
    parse_antigravity_events,
)

# ---------------------------------------------------------------------------
# Model normalisation — minor-version preservation
# ---------------------------------------------------------------------------


def test_flash_35_from_raw_and_display():
    assert _normalize_ag_model("gemini-3.5-flash", "Gemini 3.5 Flash (Low)", {}) == "flash-3.5"


def test_flash_36_from_display_when_raw_generic():
    assert _normalize_ag_model("gemini-default", "Gemini 3.6 Flash", {}) == "flash-3.6"


def test_flash_37():
    assert _normalize_ag_model("gemini-3.7-flash", "Gemini 3.7 Flash", {}) == "flash-3.7"


def test_flash_38():
    assert _normalize_ag_model("gemini-3.8-flash", "Gemini 3.8 Flash", {}) == "flash-3.8"


def test_pro_31_from_generic_raw():
    assert _normalize_ag_model("gemini-pro-default", "Gemini 3.1 Pro (High)", {}) == "pro-3.1"


def test_flash_3_major_only_no_minor():
    """gemini-3-flash-a with a display that has no minor → flash-3."""
    assert _normalize_ag_model("gemini-3-flash-a", "Gemini 3 Flash", {}) == "flash-3"


def test_pro_3_major_only_no_minor():
    assert _normalize_ag_model("gemini-3-pro", "Gemini 3 Pro", {}) == "pro-3"


def test_flash_3_from_raw_only_when_display_empty():
    assert _normalize_ag_model("gemini-3-flash", "", {}) == "flash-3"


def test_bare_flash_when_no_version():
    assert _normalize_ag_model("gemini-flash", "Gemini Flash", {}) == "flash"


def test_bare_pro_when_no_version():
    assert _normalize_ag_model("gemini-pro", "Gemini Pro", {}) == "pro"


def test_bare_flash_lite_when_no_3x_signal():
    assert _normalize_ag_model("gemini-flash-lite", "Gemini Flash Lite", {}) == "flash-lite"


def test_flash_lite_stays_major_only():
    """No versioned flash-lite-3.5 bucket — lite stays flash-lite-3."""
    assert (
        _normalize_ag_model("gemini-3.5-flash-lite", "Gemini 3.5 Flash Lite", {}) == "flash-lite-3"
    )


def test_flash_lite_3_from_major_only():
    assert _normalize_ag_model("gemini-flash-lite", "Gemini 3 Flash Lite", {}) == "flash-lite-3"


def test_raw_3x_wins_for_flash_lite_when_display_has_non_3x_minor():
    """Stale 2.5 display must not mask a major-3 lite raw id (lite analogue of raw_3x)."""
    assert _normalize_ag_model("gemini-3-flash-lite", "Gemini 2.5 Flash Lite", {}) == "flash-lite-3"


def test_non_3x_minor_falls_back_to_bare_family():
    """2.5 has no antigravity seed row → bare family (not flash-2.5)."""
    assert _normalize_ag_model("gemini-2.5-flash", "Gemini 2.5 Flash", {}) == "flash"


def test_non_family_raw_passthrough():
    assert _normalize_ag_model("gpt-oss", "", {}) == "gpt-oss"
    assert _normalize_ag_model("gpt-oss-120b", "GPT-OSS 120B", {}) == "gpt-oss-120b"


def test_non_family_raw_passes_through_despite_gemini_display():
    """Display-family fallback is scoped to gemini-prefixed raw ids only."""
    assert _normalize_ag_model("gpt-oss", "Gemini 3.5 Flash", {}) == "gpt-oss"


def test_empty_raw_with_display_family_and_version():
    assert _normalize_ag_model("", "Gemini 3.5 Flash", {}) == "flash-3.5"


def test_empty_raw_major_only_display_buckets_like_raw_present():
    """('', 'Gemini 3 Flash') must match ('gemini-3-flash-a', same) → flash-3."""
    assert _normalize_ag_model("", "Gemini 3 Flash", {}) == "flash-3"


def test_empty_raw_with_display_family_but_no_version_is_unknown():
    assert _normalize_ag_model("", "Gemini Flash", {}) == "unknown"


def test_empty_raw_and_display_is_unknown():
    assert _normalize_ag_model("", "", {}) == "unknown"


def test_empty_raw_display_without_family_is_unknown():
    assert _normalize_ag_model("", "Something Else", {}) == "unknown"


def test_gemini_default_with_flash_display():
    assert _normalize_ag_model("gemini-default", "Gemini 3.5 Flash", {}) == "flash-3.5"


def test_display_version_preferred_over_raw():
    """Display is the human-facing source of truth when both carry a minor."""
    # Raw says 3.5, display says 3.6 — trust the display.
    assert _normalize_ag_model("gemini-3.5-flash", "Gemini 3.6 Flash", {}) == "flash-3.6"


def test_unseeded_flash_minor_clamps_to_major_bucket():
    """flash-3.1 has no antigravity seed row — clamp to flash-3 (not bare flash)."""
    assert _normalize_ag_model("gemini-3.1-flash", "Gemini 3.1 Flash", {}) == "flash-3"


def test_unseeded_pro_minor_clamps_to_major_bucket():
    assert _normalize_ag_model("gemini-3.2-pro", "Gemini 3.2 Pro", {}) == "pro-3"


def test_hybrid_family_and_display_version_clamps():
    """Family from raw (pro) + version from display (3.5) must not emit pro-3.5."""
    assert _normalize_ag_model("gemini-pro-default", "Gemini 3.5 Flash", {}) == "pro-3"


def test_raw_3x_wins_when_display_has_non_3x_minor():
    """Stale non-3.x display must not mask a 3.x signal that lives in raw."""
    # Hermes probe: display 2.5, raw gemini-3.5-flash → flash-3.5 (not bare flash).
    assert _normalize_ag_model("gemini-3.5-flash", "Gemini 2.5 Flash", {}) == "flash-3.5"


def test_raw_3x_wins_when_display_first_token_is_not_minor_version():
    """`Backend v1.5` has a \\d+.\\d+ token but no 3.x — trust raw's 3.5."""
    assert _normalize_ag_model("gemini-3.5-flash", "Backend v1.5", {}) == "flash-3.5"


def test_major_only_3x_not_masked_by_non_3x_display_minor():
    """Raw major-only gemini-3 + stale non-3.x display minor → major bucket."""
    # Hermes probes: version resolves to 2.5/1.5, but looks_like_3x still holds.
    assert _normalize_ag_model("gemini-3-pro", "Gemini 2.5 Flash", {}) == "pro-3"
    assert _normalize_ag_model("gemini-3-flash-a", "Backend v1.5", {}) == "flash-3"
    # Display major-only 3 + raw non-3.x minor → major bucket (not bare family).
    assert _normalize_ag_model("gemini-2.5-flash", "Gemini 3 Flash", {}) == "flash-3"


def test_seeded_minors_match_pricing_seed():
    """_SEEDED_MINORS must match pricing_seed's antigravity versioned rows both ways.

    Seed row missing from the frozenset → silently clamps to {family}-3.
    Frozenset minor with no seed row → emits e.g. flash-3.4, which
    cost_calculator version-strips to bare flash with no warning.
    """
    import re

    from app.services.model_normalization import _SEEDED_MINORS
    from app.services.pricing_seed import PRICING_SEED

    seed_by_family: dict[str, set[str]] = {}
    for row in PRICING_SEED:
        if row.get("provider_id") != "antigravity":
            continue
        m = re.fullmatch(r"(flash|pro)-(\d+\.\d+)", str(row["model_id"]))
        if m and m.group(2).startswith("3."):
            seed_by_family.setdefault(m.group(1), set()).add(m.group(2))

    for family in sorted(set(seed_by_family) | set(_SEEDED_MINORS)):
        assert set(_SEEDED_MINORS.get(family, ())) == seed_by_family.get(family, set()), (
            f"_SEEDED_MINORS[{family!r}] and pricing_seed versioned rows disagree: "
            f"extractor={sorted(_SEEDED_MINORS.get(family, ()))} "
            f"seed={sorted(seed_by_family.get(family, set()))}"
        )


def test_call_site_default_raw_is_empty_string():
    """Missing field 19 defaults to '' (not 'unknown').

    Paths agree on versioned displays and on the family-only case both
    landing in `unknown` — placeholder raw ('gemini-3-flash-a') still
    buckets to flash-3 for the same family-only display; empty raw
    stays unknown deliberately (base parity for the version-less case).
    """
    assert _normalize_ag_model("", "Gemini Flash", {}) == "unknown"
    assert _normalize_ag_model("", "Gemini 3.5 Flash", {}) == "flash-3.5"


# ---------------------------------------------------------------------------
# Claude: raw model id wins over used_claude* flags (issue #302)
# ---------------------------------------------------------------------------


def test_raw_claude_sonnet_family_collapses():
    """claude-sonnet-4-6 + both flags → claude-sonnet (not opus)."""
    assert (
        _normalize_ag_model(
            "claude-sonnet-4-6",
            "",
            {"used_claude_conservative": "true", "used_claude": "true"},
        )
        == "claude-sonnet"
    )


def test_raw_claude_opus_family_collapses():
    assert (
        _normalize_ag_model(
            "claude-opus-4-6",
            "Claude Opus 4.6 (Thinking)",
            {"used_claude_conservative": "true", "used_claude": "true"},
        )
        == "claude-opus"
    )


def test_raw_claude_without_flags_maps_to_family():
    assert _normalize_ag_model("claude-sonnet-4-6", "", {}) == "claude-sonnet"
    assert _normalize_ag_model("claude-opus-4-5", "", {}) == "claude-opus"


def test_raw_claude_other_tier_falls_to_opus():
    """Unseeded tiers (haiku, …) share the seeded claude-opus row (issue #302)."""
    assert _normalize_ag_model("claude-haiku-4-5", "", {}) == "claude-opus"


def test_raw_claude_case_insensitive():
    """Uppercase slug must not fall through to the Gemini path."""
    assert _normalize_ag_model("CLAUDE-SONNET-4-6", "", {}) == "claude-sonnet"
    assert _normalize_ag_model("Claude-Opus-4-6", "", {}) == "claude-opus"


def test_raw_aliased_claude_slug_collapses():
    """Prefixed aliases (anthropic-claude-…) still hit the family bucket."""
    assert _normalize_ag_model("anthropic-claude-sonnet-4-6", "", {}) == "claude-sonnet"
    assert _normalize_ag_model("anthropic-claude-opus-4-6", "", {}) == "claude-opus"


def test_empty_raw_display_wins_over_latched_flags():
    """Empty raw + Gemini display + flags → Gemini bucket (display first)."""
    assert (
        _normalize_ag_model(
            "",
            "Gemini 3.8 Flash",
            {"used_claude_conservative": "true", "used_claude": "true"},
        )
        == "flash-3.8"
    )


def test_raw_gemini_wins_over_claude_flags():
    """Sticky used_claude* flags must not stamp Gemini-raw turns as Claude."""
    assert (
        _normalize_ag_model(
            "gemini-3.8-flash",
            "Gemini 3.8 Flash",
            {"used_claude_conservative": "true", "used_claude": "true"},
        )
        == "flash-3.8"
    )


def test_raw_generic_gemini_wins_over_claude_flags():
    """gemini-pro-default + flags → Gemini path, not claude-opus."""
    assert (
        _normalize_ag_model(
            "gemini-pro-default",
            "Gemini 3.1 Pro (High)",
            {"used_claude": "true"},
        )
        == "pro-3.1"
    )


def test_raw_non_family_wins_over_claude_flags():
    assert (
        _normalize_ag_model(
            "gpt-oss",
            "",
            {"used_claude_conservative": "true", "used_claude": "true"},
        )
        == "gpt-oss"
    )


def test_empty_raw_conservative_flag_maps_to_opus():
    """Flags are only consulted when raw is empty (defensive fallback)."""
    assert (
        _normalize_ag_model(
            "",
            "",
            {"used_claude_conservative": "true", "used_claude": "true"},
        )
        == "claude-opus"
    )


def test_empty_raw_used_claude_only_maps_to_sonnet():
    assert _normalize_ag_model("", "", {"used_claude": "true"}) == "claude-sonnet"


def test_empty_raw_no_flags_takes_display_path():
    """Empty raw + no flags → display-only Gemini path (flags not required)."""
    assert _normalize_ag_model("", "Gemini 3.5 Flash", {}) == "flash-3.5"
    assert _normalize_ag_model("", "", {}) == "unknown"


def test_used_claude_false_is_ignored():
    assert (
        _normalize_ag_model(
            "gemini-3.5-flash",
            "Gemini 3.5 Flash",
            {"used_claude": "false", "used_claude_conservative": "false"},
        )
        == "flash-3.5"
    )


def test_used_claude_non_true_value_is_ignored():
    assert (
        _normalize_ag_model("gemini-3.5-flash", "Gemini 3.5 Flash", {"used_claude": "yes"})
        == "flash-3.5"
    )


# ---------------------------------------------------------------------------
# Effort extraction from display name
# ---------------------------------------------------------------------------


def test_effort_high():
    assert _extract_ag_effort("Gemini 3.1 Pro (High)") == "high"


def test_effort_medium():
    assert _extract_ag_effort("Gemini 3.5 Flash (Medium)") == "medium"


def test_effort_low():
    assert _extract_ag_effort("Gemini 3.5 Flash (Low)") == "low"


def test_effort_case_insensitive():
    assert _extract_ag_effort("Gemini 3.1 Pro (HIGH)") == "high"
    assert _extract_ag_effort("Gemini 3.1 Pro (low)") == "low"


def test_effort_thinking_is_none():
    assert _extract_ag_effort("Gemini 3.1 Pro (Thinking)") is None


def test_effort_absent_is_none():
    assert _extract_ag_effort("Gemini 3.1 Pro") is None


def test_effort_empty_is_none():
    assert _extract_ag_effort("") is None


def test_effort_not_trailing_is_none():
    """Only a trailing parenthesized effort suffix counts."""
    assert _extract_ag_effort("(High) Gemini 3.1 Pro") is None


# ---------------------------------------------------------------------------
# Model normalisation — Gemini 4 Argon (issue #686)
# ---------------------------------------------------------------------------


def test_argon_raw_id_drops_the_trial_suffix():
    """The raw id carries a "-trial" suffix; the pricing id does not."""
    assert (
        _normalize_ag_model("gemini-4-argon-trial", "Gemini 4 Argon (High)", {}) == "gemini-4-argon"
    )


def test_argon_canonical_raw_id_is_unchanged():
    assert _normalize_ag_model("gemini-4-argon", "Gemini 4 Argon", {}) == "gemini-4-argon"


def test_argon_from_display_when_raw_is_empty():
    assert _normalize_ag_model("", "Gemini 4 Argon (High)", {}) == "gemini-4-argon"


def test_argon_from_display_when_raw_is_generic():
    assert _normalize_ag_model("gemini-default", "Gemini 4 Argon (High)", {}) == "gemini-4-argon"


def test_argon_preview_raw_id_is_canonicalised():
    assert _normalize_ag_model("gemini-4-argon-preview", "", {}) == "gemini-4-argon"


def test_non_gemini_raw_id_passes_through_even_with_argon_display():
    """A non-family raw id stays verbatim, same contract as the family fallback."""
    assert _normalize_ag_model("gpt-oss", "Gemini 4 Argon (High)", {}) == "gpt-oss"


def test_argon_is_not_confused_with_the_tier_buckets():
    """Argon is priced as its own family, not as pro/flash."""
    assert _normalize_ag_model("gemini-4-argon-trial", "", {}) != "pro"
    assert _normalize_ag_model("gemini-4-argon-trial", "", {}) != "flash"


def test_lookalike_id_is_not_argon():
    """Only the exact Argon family matches — a look-alike slug passes through."""
    assert _normalize_ag_model("gemini-4-argonoid", "Gemini 4 Argonoid", {}) == "gemini-4-argonoid"


@pytest.mark.parametrize(
    ("raw", "display", "expected"),
    [
        ("gemini-4-hydrogen", "Gemini 4 Hydrogen (Medium)", "gemini-4-hydrogen"),
        ("gemini-4-hydrogen-preview", "", "gemini-4-hydrogen"),
        ("", "Gemini 4 Hydrogen (Medium)", "gemini-4-hydrogen"),
        ("gemini-default", "Gemini 4 Hydrogen (Medium)", "gemini-4-hydrogen"),
        ("gemini-4-carbon", "Gemini 4 Carbon (High)", "gemini-4-carbon"),
        ("gemini-4-carbon-trial", "Gemini 4 Carbon (High)", "gemini-4-carbon"),
        ("", "Gemini 4 Carbon (High)", "gemini-4-carbon"),
        ("gemini-default", "Gemini 4 Carbon (High)", "gemini-4-carbon"),
        ("gemini", "Gemini 4 Carbon (High)", "gemini-4-carbon"),
        ("gemini-4-neon", "Gemini 4 Neon (Medium)", "gemini-4-neon"),
        ("gemini-4-neon-preview", "", "gemini-4-neon"),
        ("", "Gemini 4 Neon (Medium)", "gemini-4-neon"),
        ("gemini-default", "Gemini 4 Neon (Medium)", "gemini-4-neon"),
        ("gpt-oss", "Gemini 4 Hydrogen (Medium)", "gpt-oss"),
        ("gemini-3.8-flash", "Gemini 4 Carbon (High)", "flash-3.8"),
        ("gemini-helium", "Gemini Helium (High)", "gemini-4-helium"),
        ("gemini-4-helium-preview", "", "gemini-4-helium"),
        ("", "Gemini Helium (High)", "gemini-4-helium"),
        ("gemini-default", "Gemini Helium (High)", "gemini-4-helium"),
        ("gemini", "Gemini Helium (High)", "gemini-4-helium"),
        ("gpt-oss", "Gemini Helium (High)", "gpt-oss"),
        ("", "Helium", "unknown"),
        ("", "Gemini 5 Helium", "unknown"),
        ("", "Gemini 4.5 Helium", "unknown"),
        ("gemini-default", "Gemini 5 Helium", "gemini-default"),
        ("gemini-heliumx", "Gemini Heliumx", "gemini-heliumx"),
        ("gemini-4-carbonic", "Gemini 4 Carbonic", "gemini-4-carbonic"),
        ("gemini-4.5-carbon", "Gemini 4.5 Carbon", "gemini-4.5-carbon"),
        ("", "Gemini 5 Neon", "unknown"),
        ("", "Gemini 4.5 Carbon", "unknown"),
    ],
)
def test_gemini_4_codenames_normalisation(raw, display, expected):
    assert _normalize_ag_model(raw, display, {}) == expected


# ---------------------------------------------------------------------------
# Protobuf gen_metadata parsing — cache-read token field mapping
# ---------------------------------------------------------------------------


def _encode_varint(value: int) -> bytes:
    out = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        if value:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            return bytes(out)


def _encode_int_field(field_num: int, value: int) -> bytes:
    return _encode_varint((field_num << 3) | 0) + _encode_varint(value)


def _encode_bytes_field(field_num: int, payload: bytes) -> bytes:
    return _encode_varint((field_num << 3) | 2) + _encode_varint(len(payload)) + payload


def _build_gen_metadata_blob(
    *,
    model_enum: int,
    tokens_input: int,
    tokens_output: int,
    tokens_cache_read: int | None = None,
    raw_model: str = "gemini-4-helium",
    display_name: str = "Gemini Helium (High)",
) -> bytes:
    f4 = bytearray()
    f4.extend(_encode_int_field(1, model_enum))
    f4.extend(_encode_int_field(2, tokens_input))
    f4.extend(_encode_int_field(3, tokens_output))
    if tokens_cache_read is not None:
        f4.extend(_encode_int_field(5, tokens_cache_read))

    f1 = bytearray()
    f1.extend(_encode_int_field(3, model_enum))
    f1.extend(_encode_bytes_field(4, bytes(f4)))
    if raw_model:
        f1.extend(_encode_bytes_field(19, raw_model.encode("utf-8")))
    if display_name:
        f1.extend(_encode_bytes_field(21, display_name.encode("utf-8")))

    return _encode_bytes_field(1, bytes(f1))


def test_parse_antigravity_events_reads_cache_read_from_field_5(tmp_path):
    """root.1.4.1 is the model enum; root.1.4.5 carries cache-read tokens."""
    db_path = tmp_path / "conv-cache-read.db"
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute("CREATE TABLE gen_metadata (idx INTEGER, data BLOB)")
        rows = [
            # Turn 0: field 5 absent, field 1 holds model enum 1557.
            (
                0,
                _build_gen_metadata_blob(
                    model_enum=1557,
                    tokens_input=30200,
                    tokens_output=512,
                    tokens_cache_read=None,
                ),
            ),
            # Turn 1: cache hit — field 5 holds cached tokens, field 1 still 1557.
            (
                1,
                _build_gen_metadata_blob(
                    model_enum=1557,
                    tokens_input=4100,
                    tokens_output=640,
                    tokens_cache_read=27423,
                ),
            ),
            # Turn 2: cache miss / compaction — field 5 drops back to 0.
            (
                2,
                _build_gen_metadata_blob(
                    model_enum=1557,
                    tokens_input=79245,
                    tokens_output=380,
                    tokens_cache_read=0,
                ),
            ),
        ]
        conn.executemany("INSERT INTO gen_metadata (idx, data) VALUES (?, ?)", rows)
        conn.commit()
    finally:
        conn.close()

    since = datetime(2020, 1, 1, tzinfo=UTC)
    events = parse_antigravity_events([db_path], "user@example.com", since)

    assert len(events) == 3

    assert events[0].tokens_input == 30200
    assert events[0].tokens_output == 512
    assert events[0].tokens_cache_read == 0

    assert events[1].tokens_input == 4100
    assert events[1].tokens_output == 640
    assert events[1].tokens_cache_read == 27423

    assert events[2].tokens_input == 79245
    assert events[2].tokens_output == 380
    assert events[2].tokens_cache_read == 0

    assert all(e.model_id == "gemini-4-helium" for e in events)
    assert all(e.effort == "high" for e in events)
