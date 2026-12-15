"""Service-tier pricing (fast mode, batch) for `provider_pricing` rows.

An event carries `speed` ("fast" while fast mode was active, else "standard")
and `service_tier` ("standard" | "priority" | "batch"). A row names a
multiplier per tier (`fast_multiplier`, `batch_multiplier`): every rate of the
row, long-prompt tier included, is multiplied by it. Providers publish both as
a flat factor of the standard rate (OpenAI Fast is 2x, `gpt-5.5` 2.5x; Batch
0.5x; Anthropic fast mode 2x), with the long-context tier following the same
factor, so applying it after the tier is picked is exact.

Fast keys on `speed`, never on `service_tier == "priority"`: Anthropic's
`priority` is the Priority Tier commitment, which is not a per-token premium
and cannot be combined with fast mode. The Codex extractor sets `speed="fast"`
for its `priority` tier, so `speed` is the one signal both providers share.

`requested_tier` / `tier_multiplier` (Python, used by `cost_calculator`) and
`tier_factor_sql` (used by `maintenance/sql_cost`) must agree;
`tests/unit/test_pricing_tier.py` checks them against each other.
"""

from __future__ import annotations

from typing import Any, Protocol

from sqlalchemy import case, literal

FAST = "fast"
BATCH = "batch"


class _Tiered(Protocol):
    @property
    def fast_multiplier(self) -> float | None:
        """Factor applied to every rate in fast mode, or None (not published)."""
        raise NotImplementedError

    @property
    def batch_multiplier(self) -> float | None:
        """Factor applied to every rate for a batch event, or None."""
        raise NotImplementedError


def requested_tier(speed: str | None, service_tier: str | None) -> str | None:
    """The priced tier an event asks for: `fast`, `batch`, or None (standard).

    Fast wins (the two cannot co-occur: fast mode is unavailable with Batch)."""
    if speed == FAST:
        return FAST
    if service_tier == BATCH:
        return BATCH
    return None


def tier_multiplier(row: _Tiered, speed: str | None, service_tier: str | None) -> float:
    """Factor to apply to every rate of `row`; 1.0 for a standard event and for
    a tier the row has no multiplier for (see `missing_tier`)."""
    tier = requested_tier(speed, service_tier)
    if tier == FAST:
        return 1.0 if row.fast_multiplier is None else row.fast_multiplier
    if tier == BATCH:
        return 1.0 if row.batch_multiplier is None else row.batch_multiplier
    return 1.0


def missing_tier(row: _Tiered, speed: str | None, service_tier: str | None) -> str | None:
    """The requested tier `row` publishes no multiplier for, else None."""
    tier = requested_tier(speed, service_tier)
    if tier == FAST and row.fast_multiplier is None:
        return FAST
    if tier == BATCH and row.batch_multiplier is None:
        return BATCH
    return None


def tier_factor_sql(row: _Tiered, speed_column: Any, service_tier_column: Any) -> Any | None:
    """SQL twin of `tier_multiplier` over the event's columns, or `None` when
    the row has no multiplier at all (nothing to apply)."""
    whens = []
    if row.fast_multiplier is not None:
        whens.append((speed_column == FAST, literal(row.fast_multiplier)))
    if row.batch_multiplier is not None:
        # `tier_multiplier` lets fast win; a fast event is never matched here.
        whens.append(
            (
                (service_tier_column == BATCH)
                & ((speed_column.is_(None)) | (speed_column != FAST)),
                literal(row.batch_multiplier),
            )
        )
    if not whens:
        return None
    return case(*whens, else_=literal(1.0))
