"""Atomic upsert into usage_period_rollup per event."""

from datetime import UTC, datetime
from math import isclose
from typing import Any

from sqlalchemy import bindparam, text
from sqlmodel import Session

from app.models.db import UsageEvent, UsagePeriodRollup


def _period_keys(ts: datetime) -> list[tuple[str, str]]:
    """Return (period_type, period_key) tuples for a given event timestamp."""
    return [
        ("hour", ts.strftime("%Y-%m-%dT%H")),
        ("day", ts.strftime("%Y-%m-%d")),
        ("month", ts.strftime("%Y-%m")),
        ("year", ts.strftime("%Y")),
        ("lifetime", "all"),
    ]


_INDEX_ELEMENTS = (
    "provider_id",
    "account_id",
    "period_type",
    "period_key",
    "model_id",
    "sidecar_id",
)


_ROLLUP_TABLE = UsagePeriodRollup.__table__  # type: ignore[attr-defined]

# Additive per-event columns summed into each rollup grain (msgs is +/-1).
_SUM_FIELDS = (
    "tokens_input",
    "tokens_output",
    "tokens_cache_read",
    "tokens_cache_create",
    "tokens_reasoning",
    "cost_usd",
    "cost_input",
    "cost_output",
    "cost_cache_read",
    "cost_cache_create",
)


_KEY_COLUMNS = _INDEX_ELEMENTS
_TOLERANCE = 1e-6
_VALUE_COLUMNS = ("msgs", *_SUM_FIELDS)
# The raw statements below name every column; a column added to the model (even a
# nullable one, which the ORM would fill with its default) must be added here too.
if {c.name for c in _ROLLUP_TABLE.c} - {"id"} != {*_KEY_COLUMNS, *_VALUE_COLUMNS, "last_updated"}:
    raise RuntimeError("usage_period_rollup columns changed: update period_rollups' statements")

# One fixed statement per direction, built once: SQLAlchemy compiles and caches a
# constant ``text()`` statement, and each event's rows go through it as a single
# executemany. Building an ORM upsert per row (20 per event, each with a dozen
# column expressions) spent ~25 ms of SQLAlchemy statement construction per event,
# which made a 1000-event sidecar batch hold the event loop for tens of seconds.
# ``excluded.<col>`` is the inserted row's value, so ON CONFLICT adds the same
# deltas the per-row expressions did.
_UPSERT_SQL = text(
    f"INSERT INTO usage_period_rollup ({', '.join((*_KEY_COLUMNS, *_VALUE_COLUMNS, 'last_updated'))}) "  # noqa: S608
    f"VALUES ({', '.join(':' + c for c in (*_KEY_COLUMNS, *_VALUE_COLUMNS, 'last_updated'))}) "
    f"ON CONFLICT ({', '.join(_INDEX_ELEMENTS)}) DO UPDATE SET "
    + ", ".join(f"{c} = {c} + excluded.{c}" for c in _VALUE_COLUMNS)
    + ", last_updated = excluded.last_updated"
).bindparams(bindparam("last_updated", type_=_ROLLUP_TABLE.c.last_updated.type))

# Subtraction only ever adjusts an existing row: with no row there is nothing to
# subtract from, and an upsert would insert negative totals (e.g. on a DB whose
# events were imported without rollup replays).
_SUBTRACT_SQL = text(
    "UPDATE usage_period_rollup SET "  # noqa: S608
    + ", ".join(f"{c} = {c} + :{c}" for c in _VALUE_COLUMNS)
    + ", last_updated = :last_updated WHERE "
    + " AND ".join(f"{c} = :{c}" for c in _KEY_COLUMNS)
).bindparams(bindparam("last_updated", type_=_ROLLUP_TABLE.c.last_updated.type))


def update_rollups_for_event(session: Session, ev: UsageEvent, *, sign: int = 1) -> None:
    """Atomically upsert the rollup rows touched by this event.

    ``sign=-1`` subtracts the event instead (used when an event is
    re-attributed to another account — its contribution moves between the
    two accounts' rollup rows).

    Uses INSERT … ON CONFLICT DO UPDATE so the SELECT + mutate + UPDATE
    sequence is collapsed into one statement. SQLite serialises writes
    under EXCLUSIVE lock, so concurrent ingests can no longer lose
    increments through the read-modify-write window.

    Caller owns the transaction — this function does not commit.

    Grain matrix: ('',''), (model_id,''), ('',sidecar_id), (model_id,sidecar_id).
    When model_id is empty/None the matrix deduplicates to 2 unique grains.
    """
    if sign not in (1, -1):
        raise ValueError(f"sign must be 1 or -1, not {sign!r}")
    grains: list[tuple[str, str]] = [
        ("", ""),
        (ev.model_id or "", ""),
        ("", ev.sidecar_id or ""),
        (ev.model_id or "", ev.sidecar_id or ""),
    ]
    # Dedupe while preserving order.
    unique_grains = list(dict.fromkeys(grains))
    values: dict[str, Any] = {field: sign * (getattr(ev, field) or 0) for field in _SUM_FIELDS}
    values["msgs"] = sign
    values["last_updated"] = datetime.now(UTC)
    rows = [
        {
            "provider_id": ev.provider_id,
            "account_id": ev.account_id,
            "period_type": period_type,
            "period_key": period_key,
            "model_id": model_id,
            "sidecar_id": sidecar_id,
            **values,
        }
        for period_type, period_key in _period_keys(ev.ts)
        for model_id, sidecar_id in unique_grains
    ]
    session.execute(_UPSERT_SQL if sign == 1 else _SUBTRACT_SQL, rows)


# (period_type, SQLite strftime format-or-literal) — mirrors _period_keys
# above exactly (same names, same formats) so a rebuilt rollup and a
# per-event-replayed one produce identical period_key strings.
_PERIOD_KEY_SQL: tuple[tuple[str, str], ...] = (
    ("hour", "strftime('%Y-%m-%dT%H', ts)"),
    ("day", "strftime('%Y-%m-%d', ts)"),
    ("month", "strftime('%Y-%m', ts)"),
    ("year", "strftime('%Y', ts)"),
    ("lifetime", "'all'"),
)

# (model_id expression, sidecar_id expression, extra WHERE clause or None) —
# mirrors update_rollups_for_event's grain-matrix dedupe: the (model_id, '')
# and ('', sidecar_id) grains only add a row distinct from ('', '') when
# that field is actually non-empty, and (model_id, sidecar_id) only when
# both are. Without these guards a bulk rebuild would insert duplicate rows
# for every event whose model_id or sidecar_id happens to be empty.
_GRAINS: tuple[tuple[str, str, str | None], ...] = (
    ("''", "''", None),
    ("COALESCE(model_id, '')", "''", "COALESCE(model_id, '') <> ''"),
    ("''", "COALESCE(sidecar_id, '')", "COALESCE(sidecar_id, '') <> ''"),
    (
        "COALESCE(model_id, '')",
        "COALESCE(sidecar_id, '')",
        "COALESCE(model_id, '') <> '' AND COALESCE(sidecar_id, '') <> ''",
    ),
)

_SUM_SELECT = ", ".join(f"COALESCE({f}, 0) AS {f}" for f in _SUM_FIELDS)
_SUM_AGG = ", ".join(f"SUM({f})" for f in _SUM_FIELDS)


def rebuild_rollups_for_providers(session: Session, providers: list[str] | None) -> int:
    """Recompute rollups for every (provider_id, account_id) pair currently
    seen in usage_events for the given providers (`None` = every provider) —
    the coarser, whole-provider counterpart to `rebuild_rollups_for_pairs`
    for a repair that doesn't already know which specific pairs it touched
    (e.g. `scripts/recost_events.py`'s Phase C, which recomputes cost for a
    whole provider at once). Returns the number of pairs rebuilt.
    """
    stmt = "SELECT DISTINCT provider_id, account_id FROM usage_events WHERE kind = 'message'"
    params: dict[str, object] = {}
    if providers:
        placeholders = ", ".join(f":p{i}" for i in range(len(providers)))
        stmt += f" AND provider_id IN ({placeholders})"
        params = {f"p{i}": p for i, p in enumerate(providers)}
    pairs = {(row.provider_id, row.account_id) for row in session.execute(text(stmt), params)}
    rebuild_rollups_for_pairs(session, pairs)
    return len(pairs)


def rebuild_rollups_for_pairs(session: Session, pairs: set[tuple[str, str]]) -> None:
    """Recompute rollups for ``(provider_id, account_id)`` pairs from events.

    Events are the source of truth; this drops the pairs' rollup rows and
    replaces them with a set-based re-aggregation — the same grains and
    period keys ``update_rollups_for_event`` would produce by replaying every
    event, but as one ``GROUP BY`` per grain instead of ~20 upserts per
    event. On a pair with tens of thousands of events, replaying was minutes
    of round trips; this is a handful of aggregate queries. Caller owns the
    transaction.
    """
    # Bound explicitly through the column's own DateTime type rather than
    # left to the DBAPI driver's default adapter for a bare tz-aware
    # datetime — that adapter (used only when a raw text() bind carries no
    # declared type) keeps the "+00:00" offset, while every other write path
    # to this table goes through the ORM and stores a naive UTC string. A
    # mixed column made loading + comparing rows across pairs unreliable.
    now_col_type = UsagePeriodRollup.__table__.c.last_updated.type  # type: ignore[attr-defined]
    now = bindparam("now", datetime.now(UTC), type_=now_col_type)

    for provider_id, account_id in sorted(pairs):
        session.execute(
            text("DELETE FROM usage_period_rollup WHERE provider_id = :p AND account_id = :a"),
            {"p": provider_id, "a": account_id},
        )
        for select_sql in _grain_selects():
            session.execute(
                text(
                    "INSERT INTO usage_period_rollup "  # noqa: S608
                    "(provider_id, account_id, period_type, period_key, model_id, sidecar_id, "
                    "msgs, tokens_input, tokens_output, tokens_cache_read, tokens_cache_create, "
                    "tokens_reasoning, cost_usd, cost_input, cost_output, cost_cache_read, "
                    "cost_cache_create, last_updated) "
                    f"SELECT *, :now FROM ({select_sql})"
                ).bindparams(now),
                {"p": provider_id, "a": account_id},
            )


def _grain_selects() -> list[str]:
    """One aggregate SELECT per grain for the events of the pair bound to :p/:a,
    with the columns in ``(*_KEY_COLUMNS, *_VALUE_COLUMNS)`` order."""
    selects = []
    for model_expr, sidecar_expr, extra_where in _GRAINS:
        where = "provider_id = :p AND account_id = :a AND kind = 'message'"
        if extra_where:
            where = f"{where} AND {extra_where}"
        # Interpolates only fixed column names and the module-level
        # _PERIOD_KEY_SQL/_GRAINS/_SUM_FIELDS constants above — never
        # request input. provider_id/account_id are bound parameters.
        union = " UNION ALL ".join(
            f"SELECT provider_id, account_id, '{period_type}' AS period_type, "  # noqa: S608
            f"{period_key_sql} AS period_key, {model_expr} AS model_id, "
            f"{sidecar_expr} AS sidecar_id, {_SUM_SELECT} "
            f"FROM usage_events WHERE {where}"
            for period_type, period_key_sql in _PERIOD_KEY_SQL
        )
        selects.append(
            "SELECT provider_id, account_id, period_type, period_key, model_id, "  # noqa: S608
            f"sidecar_id, COUNT(*), {_SUM_AGG} "
            f"FROM ({union}) "
            "GROUP BY provider_id, account_id, period_type, period_key, model_id, sidecar_id"
        )
    return selects


def totals_match(column: str, a: float, b: float) -> bool:
    """Compare one stored total with its recomputed value: counts and tokens
    exactly, costs with a tolerance."""
    if column.startswith("cost_"):
        return isclose(a, b, abs_tol=_TOLERANCE)
    return a == b


def rollups_match_events(session: Session, provider_id: str, account_id: str) -> bool:
    """Whether the pair's rollup rows are what ``rebuild_rollups_for_pairs`` would
    write. Read-only. Rows subtracted down to zero count as absent; costs are
    compared with a tolerance (`totals_match`), since summing order changes the
    last bits."""
    params = {"p": provider_id, "a": account_id}

    def _rows(statements: list[str]) -> dict[tuple, tuple]:
        keys = len(_KEY_COLUMNS)
        return {
            tuple(row[:keys]): tuple(v or 0 for v in row[keys:])
            for statement in statements
            for row in session.execute(text(statement), params)
            if any(abs(v or 0) > _TOLERANCE for v in row[keys:])
        }

    stored = _rows(
        [
            f"SELECT {', '.join((*_KEY_COLUMNS, *_VALUE_COLUMNS))} FROM usage_period_rollup "  # noqa: S608
            "WHERE provider_id = :p AND account_id = :a"
        ]
    )
    expected = _rows(_grain_selects())
    return stored.keys() == expected.keys() and all(
        totals_match(column, a, b)
        for key, values in expected.items()
        for column, a, b in zip(_VALUE_COLUMNS, values, stored[key], strict=True)
    )
