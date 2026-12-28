"""Which OpenCode usage the console log already covers.

The console request log and the sidecar's local events (Hermes, the OpenCode CLI) describe the same
requests. While the console is the source for an account, the sidecar's copies of that account's
requests must not be counted as well. An event with no account of its own (Hermes names none) is
covered only when every OpenCode account the server knows of is read from the console, because
until then it might belong to one that is not.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field

from sqlmodel import Session, col, select

from app.models.db import CredentialSource, OpenCodeConsoleState, PendingUsageEvent, ProviderConfig
from app.services.account_identity import canonical_account_id

PROVIDER_ID = "opencode"
# Source id of the events the console collector writes (a sidecar may not claim it).
CONSOLE_SIDECAR_ID = "opencode-console"
# Every console event id is this prefix and the request id.
EVENT_ID_PREFIX = "opencode-console|"
# A console account that has not read cleanly for this long no longer supersedes the sidecar.
FRESH_SECONDS = 2 * 24 * 3600
GOOD_OUTCOMES = frozenset({"ok", "truncated"})


# ``(start_ms, end_ms)``, both exclusive; ``end_ms`` 0 is a hole that has not recovered.
Holes = tuple[tuple[int, int], ...]


def holes_of(state: OpenCodeConsoleState) -> Holes:
    """The account's coverage holes, the single hole of an earlier release included."""
    if state.holes_json is None:
        if not state.hole_start_ms:
            return ()
        return ((state.hole_start_ms, state.hole_end_ms),)
    return tuple((int(start), int(end)) for start, end in json.loads(state.holes_json))


def in_holes(ts_ms: int, holes: Holes) -> bool:
    return any(start < ts_ms and (not end or ts_ms < end) for start, end in holes)


@dataclass(frozen=True)
class Window:
    """What the console has read for one account: from ``since_ms`` on, bar the ``holes``."""

    since_ms: int
    holes: Holes = ()

    def holds(self, ts_ms: int) -> bool:
        return ts_ms >= self.since_ms and not in_holes(ts_ms, self.holes)


@dataclass(frozen=True)
class Coverage:
    healthy: dict[str, Window] = field(default_factory=dict)
    all_covered: bool = False

    def covers(self, account_id: str, ts_ms: int, *, account_known: bool) -> bool:
        """Whether an event at ``ts_ms`` is already in the console log."""
        if account_known:
            window = self.healthy.get(canonical_account_id(account_id))
            return window is not None and window.holds(ts_ms)
        return self.all_covered and all(w.holds(ts_ms) for w in self.healthy.values())

    @property
    def newest_start_ms(self) -> int:
        return max((w.since_ms for w in self.healthy.values()), default=0)


def console_coverage(session: Session, *, now: float | None = None) -> Coverage:
    cutoff = (time.time() if now is None else now) - FRESH_SECONDS
    healthy = {
        canonical_account_id(row.account_id): Window(row.covered_since_ms, holes_of(row))
        for row in session.exec(select(OpenCodeConsoleState)).all()
        if row.last_outcome in GOOD_OUTCOMES
        and row.last_cycle_at >= cutoff
        and row.covered_since_ms
    }
    if not healthy:
        return Coverage()
    known = {
        canonical_account_id(account_id)
        for account_id in session.exec(
            select(ProviderConfig.account_id).where(
                ProviderConfig.provider_id == PROVIDER_ID,
                ProviderConfig.enabled == True,  # noqa: E712 — SQLModel needs the ==
                ProviderConfig.archived == False,  # noqa: E712
            )
        ).all()
    } | {
        canonical_account_id(account_id)
        for account_id in session.exec(
            select(CredentialSource.account_id).where(
                CredentialSource.provider_id == PROVIDER_ID,
                CredentialSource.enabled == True,  # noqa: E712
            )
        ).all()
    }
    known.discard("default")
    return Coverage(healthy=healthy, all_covered=known <= set(healthy))


def retire_superseded_pending(session: Session, coverage: Coverage) -> int:
    """Drop held OpenCode events the console already covers; the caller commits.

    Left in the queue they would be listed as unassigned usage, and assigning one would count
    a request twice. Only events inside the covered window go.
    """
    if not coverage.all_covered:
        return 0
    from datetime import UTC, datetime

    since = datetime.fromtimestamp(coverage.newest_start_ms / 1000, tz=UTC)
    rows = session.exec(
        select(PendingUsageEvent).where(
            PendingUsageEvent.provider_id == PROVIDER_ID,
            col(PendingUsageEvent.ts) >= since,
        )
    ).all()
    retired = 0
    for row in rows:
        # A hole is a stretch the console skipped on purpose: its held events stay.
        ts_ms = int(row.ts.timestamp() * 1000)
        in_hole = any(in_holes(ts_ms, w.holes) for w in coverage.healthy.values())
        if not in_hole and _in_go_log(row.payload_json):
            session.delete(row)
            retired += 1
    return retired


def _in_go_log(payload_json: str | None) -> bool:
    """Whether a held event is a Go-tier request, the only kind the console log lists."""
    try:
        payload = json.loads(payload_json) if payload_json else {}
    except (TypeError, ValueError):
        return False
    raw = payload.get("raw_provider_id") if isinstance(payload, dict) else None
    return raw in (None, "opencode-go")
