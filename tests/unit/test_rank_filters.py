"""RankFilters and metric_order_expr: shared WHERE/params and sort-key SQL."""

from datetime import UTC, datetime

from app.services.queries.shared import RankFilters, metric_order_expr


def test_conditions_cover_every_filter_in_a_stable_order():
    since = datetime(2026, 1, 1, tzinfo=UTC)
    until = datetime(2026, 1, 2, tzinfo=UTC)
    filters = RankFilters(
        since=since,
        until=until,
        provider_id="anthropic",
        account_id="acc-1",
        sidecar_id="host-1",
    )
    assert filters.conditions() == [
        "ts >= :since",
        "ts < :until",
        "provider_id = :provider_id",
        "account_id = :account_id",
        "sidecar_id = :sidecar_id",
    ]
    assert filters.where_sql() == " AND ".join(filters.conditions())
    assert filters.and_sql() == " ".join(f"AND {clause}" for clause in filters.conditions())


def test_alias_prefixes_every_column():
    filters = RankFilters(
        since=datetime(2026, 1, 1, tzinfo=UTC),
        provider_id="codex",
        sidecar_id="host-1",
        alias="e.",
    )
    assert filters.conditions() == [
        "e.ts >= :since",
        "e.provider_id = :provider_id",
        "e.sidecar_id = :sidecar_id",
    ]


def test_empty_filters_add_no_sql():
    filters = RankFilters()
    assert filters.conditions() == []
    assert filters.where_sql() == ""
    assert filters.and_sql() == ""
    assert filters.params() == {}


def test_params_bind_only_active_filters_and_format_utc_lexically():
    since = datetime(2026, 1, 1, 10, 30, 5, 123456, tzinfo=UTC)
    until = datetime(2026, 1, 2, 0, 0, tzinfo=UTC)
    filters = RankFilters(
        since=since,
        until=until,
        provider_id="anthropic",
        account_id="",
        sidecar_id="host-1",
    )
    assert filters.params(limit=15) == {
        "limit": 15,
        "since": "2026-01-01 10:30:05.123456",
        "until": "2026-01-02 00:00:00.000000",
        "provider_id": "anthropic",
        "sidecar_id": "host-1",
    }
    assert filters.params() == {
        "since": "2026-01-01 10:30:05.123456",
        "until": "2026-01-02 00:00:00.000000",
        "provider_id": "anthropic",
        "sidecar_id": "host-1",
    }


def test_metric_order_expr_matches_the_displayed_metric():
    assert metric_order_expr("cost") == "SUM(cost_usd)"
    assert metric_order_expr("cost", exclude_cache=True) == (
        "SUM(cost_usd - cost_cache_read - cost_cache_create)"
    )
    assert metric_order_expr("tokens") == (
        "SUM(tokens_input + tokens_output + tokens_cache_read "
        "+ tokens_cache_create + tokens_reasoning)"
    )
    assert metric_order_expr("tokens", exclude_cache=True) == (
        "SUM(tokens_input + tokens_output + tokens_reasoning)"
    )
    assert metric_order_expr("sessions") == "COUNT(DISTINCT session_id)"
    assert metric_order_expr("sessions", exclude_cache=True) == "COUNT(DISTINCT session_id)"
