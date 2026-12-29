"""Tokens one percent of a quota window buys, per quota series.

Reads closed windows in ``usage_windows``. The percentage is always the one of the
total row (``model_id == ""`` and ``sidecar_id == ""``); the breakdown rows carry
the same window-level ``pct_used``, so a rate per row would be meaningless.

The total row's tokens are every event of the account in the window. A per-model
quota series therefore takes its tokens from the per-model breakdown rows
(``model_id != ""``, ``sidecar_id == ""``) of the models it covers.
"""

from collections.abc import Sequence
from datetime import datetime
from statistics import median
from typing import Any

from sqlmodel import Session, col, select

from app.models.db import UsageWindow
from app.models.utc_datetime import iso_utc
from app.services.forecast_trend import is_coarse_quantized
from app.services.queries.quota_series_models import series_covers_model
from app.services.queries.snapshots import dedup_closed_windows

# Below this a window's percentage is mostly rounding, and the rate with it.
MIN_PCT_USED = 5.0
MIN_WINDOWS = 3


def _window_key(w: UsageWindow) -> tuple[str, str, str, datetime, datetime, str, str]:
    """What the total row and the breakdown rows of one closed window share."""
    return (
        w.provider_id,
        w.account_id,
        w.window_type,
        w.window_start,
        w.window_end,
        w.series_model_id,
        w.series_variant,
    )


def _point(w: UsageWindow, pct: float, rows: Sequence[UsageWindow]) -> dict[str, Any]:
    """One window's rate: ``w``'s percentage, the tokens of ``rows``."""
    # Same five components as the window totals on the History page.
    no_cache = sum(r.tokens_input + r.tokens_output + r.tokens_reasoning for r in rows)
    tokens = no_cache + sum(r.tokens_cache_read + r.tokens_cache_create for r in rows)
    return {
        "window_end": iso_utc(w.window_end),
        "pct_used": pct,
        "tokens": tokens,
        "tokens_no_cache": no_cache,
        "tokens_per_pct": tokens / pct,
        "tokens_per_pct_no_cache": no_cache / pct,
    }


def _summary(rates: Sequence[float]) -> dict[str, float | None]:
    """Median rate, full-window estimate and recent-vs-earlier change.

    ``rates`` is in window order. The newest half (rounded down) is compared
    with everything before it.
    """
    empty: dict[str, float | None] = {
        "tokens_per_pct": None,
        "full_window_tokens": None,
        "change_pct": None,
        "session_pct_of_week": None,
    }
    if len(rates) < MIN_WINDOWS:
        return empty
    rate = median(rates)
    split = len(rates) - len(rates) // 2
    earlier = median(rates[:split])
    change = (median(rates[split:]) / earlier - 1) * 100 if earlier else None
    return {**empty, "tokens_per_pct": rate, "full_window_tokens": rate * 100, "change_pct": change}


def _set_session_share(series: list[dict[str, Any]]) -> None:
    """On each session series, how much of the matching week one full session uses."""
    weekly = {
        (s["provider_id"], s["account_id"], s["series_model_id"], s["series_variant"]): s
        for s in series
        if s["window_type"] == "weekly"
    }
    for s in series:
        if s["window_type"] != "session":
            continue
        week = weekly.get(
            (s["provider_id"], s["account_id"], s["series_model_id"], s["series_variant"])
        )
        if week is None:
            continue
        for mode in ("with_cache", "without_cache"):
            session_rate = s[mode]["tokens_per_pct"]
            week_rate = week[mode]["tokens_per_pct"]
            if session_rate is not None and week_rate:
                # A full session is 100 session-percent of tokens; dividing by
                # the tokens of one weekly percent gives weekly percent.
                s[mode]["session_pct_of_week"] = 100 * session_rate / week_rate


def query_quota_economics(
    session: Session, *, since: datetime, until: datetime | None = None
) -> list[dict[str, Any]]:
    """One entry per quota series with a closed window ending in ``[since, until)``."""
    in_range = [UsageWindow.window_end >= since, UsageWindow.sidecar_id == ""]
    if until is not None:
        in_range.append(UsageWindow.window_end < until)
    stmt = select(UsageWindow).where(
        *in_range,
        UsageWindow.model_id == "",
        # Rows from before the series columns existed may belong to any of the
        # account's quotas, so they cannot be given a rate.
        UsageWindow.series_variant != "",
        col(UsageWindow.pct_used).is_not(None),
    )
    breakdown: dict[tuple[str, str, str, datetime, datetime, str, str], list[UsageWindow]] = {}
    for row in session.exec(
        select(UsageWindow).where(
            *in_range, UsageWindow.model_id != "", UsageWindow.series_model_id != ""
        )
    ):
        if series_covers_model(row.provider_id, row.series_model_id, row.model_id):
            breakdown.setdefault(_window_key(row), []).append(row)

    grouped: dict[tuple[str, str, str, str, str], list[UsageWindow]] = {}
    for w in dedup_closed_windows(session.exec(stmt).all()):
        key = (w.provider_id, w.account_id, w.window_type, w.series_model_id, w.series_variant)
        grouped.setdefault(key, []).append(w)

    series: list[dict[str, Any]] = []
    for key in sorted(grouped):
        provider_id, account_id, window_type, series_model_id, series_variant = key
        points = []
        for w in sorted(grouped[key], key=lambda w: w.window_end):
            if w.pct_used is None or w.pct_used < MIN_PCT_USED:
                continue
            rows = breakdown.get(_window_key(w), []) if series_model_id else [w]
            point = _point(w, w.pct_used, rows)
            # A used quota with no recorded tokens was spent somewhere Runway
            # does not see (a web chat, say); it says nothing about the rate.
            if point["tokens"]:
                points.append(point)
        if not points:
            continue
        series.append(
            {
                "provider_id": provider_id,
                "account_id": account_id,
                "window_type": window_type,
                "series_model_id": series_model_id,
                "series_variant": series_variant,
                "windows": len(points),
                "coarse": is_coarse_quantized([p["pct_used"] for p in points]),
                "points": points,
                "with_cache": _summary([p["tokens_per_pct"] for p in points]),
                "without_cache": _summary([p["tokens_per_pct_no_cache"] for p in points]),
            }
        )
    _set_session_share(series)
    return series
