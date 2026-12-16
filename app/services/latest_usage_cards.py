# app/services/latest_usage_cards.py
"""Pure helpers for LatestUsage cards and their source ids.

This is the bottom of the accumulator modules: accumulator.py,
accumulator_upsert.py and latest_usage_contributions.py import it, and it
imports none of them.
"""

import json

from app.core.utils import is_error_card_dict


def contribution_source_id(provider_id: str, sidecar_id: str) -> str:
    return (
        f"sidecar:{sidecar_id}:{provider_id}" if sidecar_id != "local" else f"server:{provider_id}"
    )


def parse_source_id(source_id: str) -> tuple[str, str, str]:
    """Return (producer kind, producer scope, provider id)."""
    parts = source_id.split(":", 2)
    if len(parts) == 2 and parts[0] == "server":
        return "server", "local", parts[1]
    if len(parts) == 3 and parts[0] == "sidecar":
        return "sidecar", parts[1], parts[2]
    raise ValueError(f"Invalid LatestUsage source id: {source_id!r}")


def _join_distinct(
    a: str | None, b: str | None, *, drop: frozenset[str] = frozenset()
) -> str | None:
    if not drop:
        if a == b or b is None:
            return a
    parts = dict.fromkeys(p for s in (a, b) for p in (s or "").split(",") if p and p not in drop)
    return ",".join(parts) or None


# Quota fields that must stay unit-consistent — don't let a token-unit enrichment
# source overwrite percentage-unit quota data from the web collector, or vice versa.
_QUOTA_FIELDS = frozenset({"used_value", "limit_value", "pct_used", "unit_type", "currency"})


def merge_card_json(existing: str | None, incoming: dict) -> str:
    """Merge an incoming card payload into an existing row's JSON; pass partial dicts, not full model_dump()."""
    if not existing:
        return json.dumps(incoming)

    existing_dict = json.loads(existing)
    merged = {**existing_dict}

    existing_unit = existing_dict.get("unit_type")
    incoming_unit = incoming.get("unit_type")
    # When units conflict (e.g. local enrichment sends tokens into a percent-based
    # quota row) protect the quota fields so the existing quota data is preserved.
    unit_mismatch = bool(existing_unit and incoming_unit and existing_unit != incoming_unit)

    # Error cards represent transient poll failures — don't let them overwrite the
    # source provenance of a previously successful card. Any other fields (health,
    # detail, error_type) still merge so the UI surfaces the error state.
    is_error_card = incoming.get("data_source") == "error" or incoming.get("remaining") == "ERR"

    # Recovery clear: a fresh non-error card carrying quota data wipes residual error
    # stamps left over from a prior failed poll. Collectors use exclude_none=True so
    # error_type=None is never sent — without this, a once-set error_type sticks
    # forever and the frontend hero filter keeps excluding the (now-healthy) row.
    incoming_has_fresh_quota = any(
        incoming.get(k) is not None for k in ("used_value", "limit_value", "pct_used")
    )
    if not is_error_card and incoming_has_fresh_quota:
        merged.pop("error_type", None)
        # Sticky stale/collection_failing: full model_dump(exclude_none=True)
        # always emits stale=False + collection_failing=False (bool defaults are
        # not None), so the loop below already clears them on the real upsert
        # path. The pops cover partial dicts (merge_card_json's documented API)
        # that carry fresh quota but omit the keys entirely — without them,
        # residual stale=True / collection_failing=True would stick.
        merged.pop("stale", None)
        merged.pop("collection_failing", None)
        # Sticky billing evidence: a card the account has since published
        # carries no billing_evidence key at all, so the "placeholder" a
        # previous poll wrote would live forever and keep the account
        # unpriceable long after it started publishing its own windows.
        merged.pop("billing_evidence", None)
        if merged.get("data_source") == "error":
            merged.pop("data_source", None)
        if merged.get("remaining") == "ERR":
            merged.pop("remaining", None)

    for key, value in incoming.items():
        if key == "by_model":
            # {} means "not populated by this source" — legitimate empty resets are unrepresentable
            if isinstance(value, dict) and value:
                merged[key] = value
        elif key in ("data_source", "input_source"):
            if is_error_card:
                pass  # preserve existing provenance; don't join "error"/"unknown" in
            else:
                # Drop stale "error" tokens accumulated from past failure cards.
                merged[key] = _join_distinct(
                    existing_dict.get(key), value, drop=frozenset({"error"})
                )
        elif value is not None:
            if unit_mismatch and key in _QUOTA_FIELDS:
                continue
            merged[key] = value

    return json.dumps(merged)


def is_error_card_json(card_json: str | None) -> bool:
    try:
        data = json.loads(card_json or "{}")
    except (json.JSONDecodeError, TypeError):
        return False
    return is_error_card_dict(data)
