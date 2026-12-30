"""Shared helpers — parse_ts and parse_period_key are needed by
more than one query module."""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RankedRows:
    """A capped ranking and the untruncated size of the ranking it came from."""

    rows: list[dict[str, Any]]
    total: int


def parse_ts(value: str | datetime | None) -> datetime | None:
    """Parse a timestamp from either a string or datetime object returned by SQLite."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    # SQLite returns ISO strings; may have 'T' or space separator, with/without tz
    s = str(value).replace(" ", "T")
    if not s.endswith("Z") and "+" not in s and len(s) <= 19:
        s += "+00:00"
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None


def sqlite_utc_timestamp(value: datetime) -> str:
    """Format a UTC timestamp like SQLite's stored ``DateTime`` text values.

    Raw SQL comparisons are lexical in SQLite. Binding ``datetime.isoformat()``
    uses ``T`` between the date and time, while persisted values use a space;
    same-day comparisons then select the wrong rows.
    """
    utc_value = value.astimezone(UTC) if value.tzinfo else value.replace(tzinfo=UTC)
    return utc_value.strftime("%Y-%m-%d %H:%M:%S.%f")


@dataclass(frozen=True)
class RankFilters:
    """WHERE predicates and bound params for a usage_events range/source filter.

    Every ranking and history query filters on the same columns; build the
    clauses and bound values once here so a new filter reaches all of them.
    ``alias`` carries the table alias with its dot (e.g. ``"e."``) for
    queries that alias ``usage_events``.
    """

    since: datetime | None = None
    until: datetime | None = None
    provider_id: str | None = None
    account_id: str | None = None
    sidecar_id: str | None = None
    alias: str = ""

    def conditions(self) -> list[str]:
        """The SQL predicates, in a stable order, with bound parameter names."""
        clauses: list[str] = []
        if self.since is not None:
            clauses.append(f"{self.alias}ts >= :since")
        if self.until is not None:
            clauses.append(f"{self.alias}ts < :until")
        if self.provider_id:
            clauses.append(f"{self.alias}provider_id = :provider_id")
        if self.account_id:
            clauses.append(f"{self.alias}account_id = :account_id")
        if self.sidecar_id:
            clauses.append(f"{self.alias}sidecar_id = :sidecar_id")
        return clauses

    def where_sql(self) -> str:
        """The predicates joined for an existing WHERE (no leading AND)."""
        return " AND ".join(self.conditions())

    def and_sql(self) -> str:
        """The predicates as AND fragments for appending to an existing WHERE."""
        return " ".join(f"AND {clause}" for clause in self.conditions())

    def params(self, **extra: Any) -> dict[str, Any]:
        """Bound values for :meth:`conditions`, plus *extra* (e.g. ``limit``)."""
        bound: dict[str, Any] = dict(extra)
        if self.since is not None:
            bound["since"] = sqlite_utc_timestamp(self.since)
        if self.until is not None:
            bound["until"] = sqlite_utc_timestamp(self.until)
        if self.provider_id:
            bound["provider_id"] = self.provider_id
        if self.account_id:
            bound["account_id"] = self.account_id
        if self.sidecar_id:
            bound["sidecar_id"] = self.sidecar_id
        return bound


def metric_order_expr(metric: str, exclude_cache: bool = False) -> str:
    """SQL aggregate for a ranking's sort key (and its matching totals).

    Mirrors the displayed metric so bar order and bar length agree, honours
    exclude-cache the same way the frontend does, and is wrapped in SUM() for
    GROUP BY queries (a bare column would order by an arbitrary row's value).
    """
    if metric == "sessions":
        return "COUNT(DISTINCT session_id)"
    if metric == "cost":
        return (
            "SUM(cost_usd - cost_cache_read - cost_cache_create)"
            if exclude_cache
            else "SUM(cost_usd)"
        )
    if exclude_cache:
        return "SUM(tokens_input + tokens_output + tokens_reasoning)"
    return (
        "SUM(tokens_input + tokens_output + tokens_cache_read "
        "+ tokens_cache_create + tokens_reasoning)"
    )


# ---------------------------------------------------------------------------
# 14.2  query_cost_forecast
# ---------------------------------------------------------------------------


def parse_period_key(key: str, period_type: str) -> datetime | None:
    """Parse a period_key into a UTC datetime."""
    try:
        if period_type == "hour":
            return datetime.strptime(key, "%Y-%m-%dT%H").replace(tzinfo=UTC)
        if period_type == "day":
            return datetime.strptime(key, "%Y-%m-%d").replace(tzinfo=UTC)
        if period_type == "month":
            return datetime.strptime(key, "%Y-%m").replace(day=1, tzinfo=UTC)
        if period_type == "year":
            return datetime.strptime(key, "%Y").replace(month=1, day=1, tzinfo=UTC)
    except ValueError:
        logger.debug("Unrecognised period_key format %r for type %r", key, period_type)
    return None
