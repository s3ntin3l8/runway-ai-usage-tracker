"""Tokens one percent of a quota window buys, per quota series.

Reads only the total rows (``model_id == ""`` and ``sidecar_id == ""``) of
closed windows in ``usage_windows``. The breakdown rows carry the same
window-level ``pct_used``, so a rate from them would be meaningless.

The total row's tokens are every event of the account in the window, also for a
per-model quota series.
"""

from collections.abc import Sequence
from datetime import datetime
from statistics import median
from typing import Any

from sqlmodel import Session, col, select

from app.models.db import UsageWindow
from app.models.utc_datetime import iso_utc
from app.services.forecast_trend import is_coarse_quantized
from app.services.queries.snapshots import dedup_closed_windows

# Below this a window's percentage is mostly rounding, and the rate with it.
MIN_PCT_USED = 5.0
MIN_WINDOWS = 3


def _point(w: UsageWindow, pct: float) -> dict[str, Any]:
    # Same five components as the window totals on the History page.
    no_cache = w.tokens_input + w.tokens_output + w.tokens_reasoning
    tokens = no_cache + w.tokens_cache_read + w.tokens_cache_create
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
    stmt = select(UsageWindow).where(
        UsageWindow.window_end >= since,
        UsageWindow.model_id == "",
        UsageWindow.sidecar_id == "",
        # Rows from before the series columns existed may belong to any of the
        # account's quotas, so they cannot be given a rate.
        UsageWindow.series_variant != "",
        col(UsageWindow.pct_used).is_not(None),
    )
    if until is not None:
        stmt = stmt.where(UsageWindow.window_end < until)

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
            point = _point(w, w.pct_used)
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
