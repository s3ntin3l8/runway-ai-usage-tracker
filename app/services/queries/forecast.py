"""Auto-extracted from app.services.event_query during the monolith split.
See app/services/queries/__init__.py for the public surface.
"""

import calendar
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, text
from sqlmodel import Session, select

from app.models.db import UsagePeriodRollup

# Card identity key for the snapshot batch cache:
# (provider_id, account_id, window_type, variant, model_id)
SnapshotCacheKey = tuple[str, str, str, str, str]


def query_pct_snapshot_buckets_batch(
    session: Session,
    *,
    since: datetime,
    until: datetime,
    bucket_seconds: int,
) -> dict[SnapshotCacheKey, list[tuple[datetime, float]]]:
    """All pct_used snapshots in [since, until], bucketed and partitioned by card identity.

    Single scan; Python-side partitioning. Each bucket keeps the last (newest)
    snapshot value in the interval — correct for a monotonically increasing gauge.

    The returned timestamp is the kept snapshot's *real* ts (not the floored
    bucket label). Consumers re-floor to their own bucket width; carrying the
    real ts lets the per-card window trim (``ts >= window_start``) rescue a
    boundary snapshot whose floored label predates ``window_start`` — matching
    the per-card SQL path, which filters raw ts before bucketing.

    Returns: {(provider_id, account_id, window_type, variant, model_id): [(ts, pct_used)]}
    """

    def _naive_utc_str(dt: datetime) -> str:
        return dt.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S.%f")

    sql = text(
        """
        WITH bucketed AS (
            SELECT
                provider_id,
                account_id,
                window_type,
                COALESCE(variant, '')  AS variant,
                COALESCE(model_id, '') AS model_id,
                (CAST(strftime('%s', ts) AS INTEGER) / :bucket_seconds)
                    * :bucket_seconds             AS bucket_epoch,
                pct_used,
                ts,
                ROW_NUMBER() OVER (
                    PARTITION BY provider_id, account_id, window_type,
                                 COALESCE(variant, ''), COALESCE(model_id, ''),
                                 (CAST(strftime('%s', ts) AS INTEGER) / :bucket_seconds)
                    ORDER BY ts DESC
                ) AS rn
            FROM quota_snapshots
            WHERE ts >= :since AND ts <= :until
              AND pct_used IS NOT NULL
        )
        SELECT provider_id, account_id, window_type, variant, model_id,
               CAST(strftime('%s', ts) AS INTEGER) AS ts_epoch, pct_used
        FROM bucketed
        WHERE rn = 1
        ORDER BY provider_id, account_id, window_type, variant, model_id, bucket_epoch ASC
        """
    )
    rows = session.exec(  # type: ignore[call-overload]
        sql,
        params={
            "since": _naive_utc_str(since),
            "until": _naive_utc_str(until),
            "bucket_seconds": bucket_seconds,
        },
    ).all()

    result: dict[SnapshotCacheKey, list[tuple[datetime, float]]] = {}
    for row in rows:
        key: SnapshotCacheKey = (
            str(row.provider_id),
            str(row.account_id),
            str(row.window_type),
            str(row.variant),
            str(row.model_id),
        )
        snapshot_ts = datetime.fromtimestamp(int(row.ts_epoch), tz=UTC)
        result.setdefault(key, []).append((snapshot_ts, float(row.pct_used)))
    return result


def _rollup_cost(row: UsagePeriodRollup, exclude_cache: bool) -> float:
    if exclude_cache:
        return max(0.0, row.cost_usd - row.cost_cache_read - row.cost_cache_create)
    return row.cost_usd


def _rollup_tokens(row: UsagePeriodRollup, exclude_cache: bool) -> int:
    tokens = row.tokens_input + row.tokens_output + row.tokens_reasoning
    return tokens if exclude_cache else tokens + row.tokens_cache_read + row.tokens_cache_create


def _previous_month_comparison(
    session: Session,
    *,
    now: datetime,
    provider_id: str | None,
    account_id: str | None,
    exclude_cache: bool,
) -> dict[str, Any] | None:
    """Last month's cost, and both months over the same completed days.

    Today is left out: a day that is still running, set against a whole one,
    would always read as a drop. None when last month is not fully tracked,
    because a month that began halfway through makes any comparison wrong.
    """
    previous = now.replace(day=1) - timedelta(days=1)
    month_key, previous_key = now.strftime("%Y-%m"), previous.strftime("%Y-%m")
    scope = [
        UsagePeriodRollup.period_type == "day",
        UsagePeriodRollup.model_id == "",
        UsagePeriodRollup.sidecar_id == "",
    ]
    if provider_id:
        scope.append(UsagePeriodRollup.provider_id == provider_id)
    if account_id:
        scope.append(UsagePeriodRollup.account_id == account_id)

    tracked_since = session.exec(select(func.min(UsagePeriodRollup.period_key)).where(*scope)).one()
    if tracked_since is None or tracked_since > f"{previous_key}-01":
        return None

    # The shorter month sets the range: 30 March compares 28 days with February.
    days = min(now.day - 1, previous.day)
    rows = session.exec(
        select(UsagePeriodRollup).where(
            *scope,
            UsagePeriodRollup.period_key >= f"{previous_key}-01",
            UsagePeriodRollup.period_key <= f"{month_key}-31",
        )
    ).all()
    total = 0.0
    cost = {month_key: 0.0, previous_key: 0.0}
    tokens = {month_key: 0, previous_key: 0}
    for row in rows:
        key, day = row.period_key[:7], int(row.period_key[8:])
        row_cost = _rollup_cost(row, exclude_cache)
        if key == previous_key:
            total += row_cost
        if day <= days:
            cost[key] += row_cost
            tokens[key] += _rollup_tokens(row, exclude_cache)
    return {
        "month": previous_key,
        "total": round(total, 6),
        "compared_days": days,
        "cost": round(cost[month_key], 6),
        "previous_cost": round(cost[previous_key], 6),
        "tokens": tokens[month_key],
        "previous_tokens": tokens[previous_key],
    }


def query_cost_forecast(
    session: Session,
    *,
    provider_id: str | None = None,
    account_id: str | None = None,
    exclude_cache: bool = False,
) -> dict[str, Any]:
    """Return a cost forecast combining current MTD with 7-day burn average.

    Algorithm:
    - MTD: sum cost_usd from period_type=month, model_id='', sidecar_id='' for current month.
    - 7d avg: sum cost_usd from period_type=day, model_id='', sidecar_id='' for the seven
              complete UTC days before today (today is left out), divided by 7
              (always divides by 7, zero-filling missing days).
    - projected_eom = MTD + (daily_avg × days_remaining).
    - With ``exclude_cache``, cache-read/create cost is removed from MTD and daily sums.
    - previous_month: see ``_previous_month_comparison``.
    """
    now = datetime.now(UTC)
    days_in_month = calendar.monthrange(now.year, now.month)[1]
    day_of_month = now.day
    days_remaining = days_in_month - day_of_month
    month_key = now.strftime("%Y-%m")
    today_key = now.strftime("%Y-%m-%d")
    seven_days_ago = (now - timedelta(days=7)).strftime("%Y-%m-%d")

    # Fetch current-month rollup rows (all-up grain: model_id='', sidecar_id='')
    mtd_stmt = select(UsagePeriodRollup).where(
        UsagePeriodRollup.period_type == "month",
        UsagePeriodRollup.period_key == month_key,
        UsagePeriodRollup.model_id == "",
        UsagePeriodRollup.sidecar_id == "",
    )
    if provider_id:
        mtd_stmt = mtd_stmt.where(UsagePeriodRollup.provider_id == provider_id)
    if account_id:
        mtd_stmt = mtd_stmt.where(UsagePeriodRollup.account_id == account_id)
    mtd_rows = list(session.exec(mtd_stmt).all())

    # Fetch daily rollup rows for the seven complete days before today (all-up grain)
    daily_stmt = select(UsagePeriodRollup).where(
        UsagePeriodRollup.period_type == "day",
        UsagePeriodRollup.model_id == "",
        UsagePeriodRollup.sidecar_id == "",
        UsagePeriodRollup.period_key >= seven_days_ago,
        UsagePeriodRollup.period_key < today_key,
    )
    if provider_id:
        daily_stmt = daily_stmt.where(UsagePeriodRollup.provider_id == provider_id)
    if account_id:
        daily_stmt = daily_stmt.where(UsagePeriodRollup.account_id == account_id)
    daily_rows = list(session.exec(daily_stmt).all())

    # Group by (provider_id, account_id)
    mtd_by_account: dict[tuple[str, str], float] = {}
    for r in mtd_rows:
        key: tuple[str, str] = (r.provider_id, r.account_id)
        cost = _rollup_cost(r, exclude_cache)
        mtd_by_account[key] = mtd_by_account.get(key, 0.0) + cost

    daily_sum_by_account: dict[tuple[str, str], float] = {}
    for r in daily_rows:
        key = (r.provider_id, r.account_id)
        cost = _rollup_cost(r, exclude_cache)
        daily_sum_by_account[key] = daily_sum_by_account.get(key, 0.0) + cost

    # Build per-account breakdown
    all_keys: set[tuple[str, str]] = set(mtd_by_account.keys()) | set(daily_sum_by_account.keys())
    by_provider: list[dict[str, Any]] = []
    total_mtd = 0.0
    total_7d_sum = 0.0

    for key in sorted(all_keys):
        pid, aid = key
        mtd = mtd_by_account.get(key, 0.0)
        seven_d_sum = daily_sum_by_account.get(key, 0.0)
        daily_avg = seven_d_sum / 7.0
        projected = mtd + daily_avg * days_remaining if daily_avg > 0 else mtd
        by_provider.append(
            {
                "provider_id": pid,
                "account_id": aid,
                "current_month_to_date": round(mtd, 6),
                "daily_burn_avg_7d": round(daily_avg, 6),
                "projected_eom": round(projected, 6),
            }
        )
        total_mtd += mtd
        total_7d_sum += seven_d_sum

    total_daily_avg = total_7d_sum / 7.0
    total_projected = (
        total_mtd + total_daily_avg * days_remaining if total_daily_avg > 0 else total_mtd
    )

    return {
        "as_of": now.isoformat(),
        "current_month_to_date": round(total_mtd, 6),
        "daily_burn_avg_7d": round(total_daily_avg, 6),
        "projected_eom": round(total_projected, 6),
        "days_in_month": days_in_month,
        "day_of_month": day_of_month,
        "days_remaining": days_remaining,
        "by_provider": by_provider,
        "previous_month": _previous_month_comparison(
            session,
            now=now,
            provider_id=provider_id,
            account_id=account_id,
            exclude_cache=exclude_cache,
        ),
    }


# ---------------------------------------------------------------------------
# 14.3  query_anomalies
# ---------------------------------------------------------------------------
