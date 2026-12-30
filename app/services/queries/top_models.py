"""Cross-provider model ranking over usage_events.

The dashboard's per-provider donuts (ModelDonut/CostDonut) split usage by
model *within* one provider+account. This ranks models across *every*
provider/account so the question "what model did I lean on most, regardless
of where I ran it" has a single answer. Groups by ``model_id`` alone,
collapsing provider/account/sidecar — the same live-events approach
``query_cumulative_live`` uses so the current-month default stays tz-correct
(the UTC-keyed rollup lags the user-local month boundary).
"""

from datetime import datetime
from typing import Any

from sqlalchemy import text
from sqlmodel import Session

from app.services.queries.shared import RankedRows, RankFilters, metric_order_expr


def rank_top_models(
    session: Session,
    *,
    since: datetime,
    until: datetime | None = None,
    metric: str = "tokens",
    exclude_cache: bool = False,
    sidecar_id: str | None = None,
    limit: int = 15,
) -> RankedRows:
    """Rank ``model_id`` across all providers/accounts in ``[since, until)``.

    Only ``kind == "message"`` rows with a non-NULL ``model_id`` count. Each
    row carries the token component sums + ``tokens_total``, ``cost_usd`` +
    ``cost_cache`` (cache_read + cache_create), ``msgs``, and ``providers``
    (the distinct providers that contributed the model).

    ``metric`` ("tokens" | "cost") chooses the sort key; ``exclude_cache``
    drops cache tokens/cost from that sort key only — the raw component fields
    stay populated so the frontend can recompute either view. Capped at
    ``limit`` rows.

    ``total`` is the number of ranked groups before the ``LIMIT`` truncated
    the result — how many models the ranking had, not how many it shows.
    """
    filters = RankFilters(since=since, until=until, sidecar_id=sidecar_id)
    order_expr = metric_order_expr(metric, exclude_cache)

    sql = text(
        f"""
        SELECT
            model_id,
            COUNT(*)                                            AS msgs,
            SUM(tokens_input + tokens_output
                + tokens_cache_read + tokens_cache_create
                + tokens_reasoning)                             AS tokens_total,
            SUM(tokens_input)                                   AS tokens_input,
            SUM(tokens_output)                                  AS tokens_output,
            SUM(tokens_cache_read)                              AS tokens_cache_read,
            SUM(tokens_cache_create)                            AS tokens_cache_create,
            SUM(tokens_reasoning)                               AS tokens_reasoning,
            SUM(cost_usd)                                       AS cost_usd,
            SUM(cost_cache_read + cost_cache_create)            AS cost_cache,
            SUM(cost_input)                                     AS cost_input,
            SUM(cost_output)                                    AS cost_output,
            SUM(cost_cache_read)                                AS cost_cache_read,
            SUM(cost_cache_create)                              AS cost_cache_create,
            GROUP_CONCAT(DISTINCT provider_id)                  AS providers_csv,
            -- The untruncated size of the ranking. A window function is
            -- evaluated after GROUP BY and before LIMIT, so this counts
            -- every group of the same filter set in the one scan that
            -- produces the rows — the count cannot disagree with them.
            COUNT(*) OVER ()                                    AS total_groups
        FROM usage_events
        WHERE kind = 'message'
          AND model_id IS NOT NULL
          {filters.and_sql()}
        GROUP BY model_id
        ORDER BY {order_expr} DESC
        LIMIT :limit
        """
    )

    params = filters.params(limit=limit)

    rows = session.exec(sql, params=params).all()  # type: ignore[call-overload]

    results: list[dict[str, Any]] = []
    for row in rows:
        providers = [p for p in (row.providers_csv or "").split(",") if p]
        results.append(
            {
                "model_id": row.model_id,
                "msgs": int(row.msgs or 0),
                "tokens_total": int(row.tokens_total or 0),
                "tokens_input": int(row.tokens_input or 0),
                "tokens_output": int(row.tokens_output or 0),
                "tokens_cache_read": int(row.tokens_cache_read or 0),
                "tokens_cache_create": int(row.tokens_cache_create or 0),
                "tokens_reasoning": int(row.tokens_reasoning or 0),
                "cost_usd": float(row.cost_usd or 0.0),
                "cost_cache": float(row.cost_cache or 0.0),
                "cost_input": float(row.cost_input or 0.0),
                "cost_output": float(row.cost_output or 0.0),
                "cost_cache_read": float(row.cost_cache_read or 0.0),
                "cost_cache_create": float(row.cost_cache_create or 0.0),
                "providers": providers,
            }
        )
    # The count rides on every row of the ranking; an empty ranking had no
    # groups to begin with.
    total = int(rows[0].total_groups) if rows else 0
    return RankedRows(rows=results, total=total)
