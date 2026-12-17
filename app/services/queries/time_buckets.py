"""Time-bucket and timestamp helpers shared by the snapshot and chart queries."""

from datetime import UTC, datetime

# Snapshot-bucket resolution for SQL downsampling. Pick the first tier whose
# threshold is >= the requested `days`. `quota_snapshots` is poll-rate granular
# (~30s per series), so without bucketing a 30-day window materialises ~860k
# rows just to return a 50-row page or a chart that visually fits a few hundred
# points.
_BUCKET_TIERS: list[tuple[float, int]] = [
    (0.1, 60),  # ≤ ~2.4h → 1-min
    (1.0, 300),  # ≤ 1d → 5-min
    (7.0, 1800),  # ≤ 7d → 30-min
    (30.0, 10800),  # ≤ 30d → 3-hour
    (90.0, 21600),  # ≤ 90d → 6-hour (keeps the weekly sawtooth visible)
    (float("inf"), 86400),  # else → 1-day
]


def bucket_seconds_for(days: float) -> int:
    for threshold, secs in _BUCKET_TIERS:
        if days <= threshold:
            return secs
    return 86400  # unreachable: last tier matches inf


def parse_sqlite_dt(value: object) -> datetime | None:
    """Coerce a value returned from a raw `text()` query into an aware UTC
    datetime. SQLAlchemy auto-decodes datetimes for ORM-mapped columns, but
    raw text queries return SQLite's storage format (TEXT with either 'T' or
    ' ' separator) as plain strings.

    SQLite stores UTC wall time with no offset, so a naive parse is tagged
    UTC; anything already offset-bearing is converted to UTC. Returning an
    aware value keeps parsed rows consistent with ORM-hydrated columns, which
    sqlmodel >= 0.0.45 reads back as aware (`UTCDateTime`).
    """
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.astimezone(UTC) if value.tzinfo else value.replace(tzinfo=UTC)
    if isinstance(value, str):
        s = value.replace("T", " ")
        # SQLite occasionally tacks on trailing whitespace or timezone hints.
        s = s.strip().rstrip("Z")
        try:
            parsed = datetime.fromisoformat(s)
        except ValueError:
            return None
        return parsed.astimezone(UTC) if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    return None
