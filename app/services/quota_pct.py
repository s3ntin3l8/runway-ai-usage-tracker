"""The one definition of how much of its quota a card has used."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from app.models.schemas import LimitCard


def percent_used(card: LimitCard | Mapping[str, Any]) -> float | None:
    """A card's percent used, or None when it carries no usable value.

    ``pct_used`` first, else the ``used_value`` of a percent-unit card, else
    ``used_value`` divided by ``limit_value``.
    """
    fields: Mapping[str, Any] = card.model_dump() if isinstance(card, LimitCard) else card
    pct = fields.get("pct_used")
    if pct is not None:
        return float(pct)
    used = fields.get("used_value")
    if used is None:
        return None
    if fields.get("unit_type") == "percent":
        return float(used)
    limit = fields.get("limit_value")
    if limit and limit > 0:
        return (used / limit) * 100.0
    return None
