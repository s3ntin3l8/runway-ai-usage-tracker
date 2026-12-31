"""Which Grok usage the cloud ledger already covers.

The Cursor dashboard's billing items list the requests made with a unified (Cursor-issued) Grok
login. The sidecar's local `xai_cli` events from that same login (`credential_origin` beginning
with `file:`) describe the same usage, so while the cloud collector is healthy for an account the
sidecar's copies of that account's unified-login events inside the covered window are not counted.

An account is covered only from its first clean cloud read on, and only while that read is fresh and
not failing; a hole (a stretch the collector skipped after a failure) stays with the sidecar.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field

from sqlmodel import Session, col, select

from app.core.source_apps import XAI_CLI
from app.models.db import CredentialSource, PendingUsageEvent, ProviderConfig, XaiCloudState
from app.services.account_identity import canonical_account_id

PROVIDER_ID = "xai"
# Source id of the events the cloud collector writes (a sidecar may not claim it).
CLOUD_SIDECAR_ID = "xai-cloud"
# Every cloud event id is this prefix and the billing item id.
EVENT_ID_PREFIX = "xai-cloud|"
# An account that has not read cleanly for this long no longer supersedes the sidecar.
FRESH_SECONDS = 2 * 24 * 3600
GOOD_OUTCOMES = frozenset({"ok", "truncated"})

# ``(start_ms, end_ms)``, both exclusive; ``end_ms`` 0 is a hole that has not recovered.
Holes = tuple[tuple[int, int], ...]


def holes_of(state: XaiCloudState) -> Holes:
    """The account's coverage holes."""
    if not state.holes_json:
        return ()
    try:
        raw = json.loads(state.holes_json)
    except (TypeError, ValueError):
        return ()
    if not isinstance(raw, list):
        return ()
    holes: list[tuple[int, int]] = []
    for item in raw:
        if not isinstance(item, list) or len(item) != 2:
            continue
        try:
            holes.append((int(item[0]), int(item[1])))
        except (TypeError, ValueError):
            continue
    return tuple(holes)


def in_holes(ts_ms: int, holes: Holes) -> bool:
    return any(start < ts_ms and (not end or ts_ms < end) for start, end in holes)


@dataclass(frozen=True)
class Window:
    """What the cloud ledger has read for one account: from ``since_ms`` on, bar the ``holes``."""

    since_ms: int
    holes: Holes = ()

    def holds(self, ts_ms: int) -> bool:
        return ts_ms >= self.since_ms and not in_holes(ts_ms, self.holes)


@dataclass(frozen=True)
class Coverage:
    healthy: dict[str, Window] = field(default_factory=dict)
    all_covered: bool = False

    def covers(self, account_id: str, ts_ms: int, *, account_known: bool) -> bool:
        """Whether an event at ``ts_ms`` is already in the cloud ledger."""
        if not account_known:
            return False
        window = self.healthy.get(canonical_account_id(account_id))
        return window is not None and window.holds(ts_ms)

    @property
    def newest_start_ms(self) -> int:
        return max((w.since_ms for w in self.healthy.values()), default=0)


def cloud_coverage(session: Session, *, now: float | None = None) -> Coverage:
    cutoff = (time.time() if now is None else now) - FRESH_SECONDS
    healthy = {
        canonical_account_id(row.account_id): Window(row.covered_since_ms, holes_of(row))
        for row in session.exec(select(XaiCloudState)).all()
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
    """Drop held unified Grok events the cloud ledger already covers; the caller commits.

    Left in the queue they would be listed as unassigned usage, and assigning one would be
    dropped as a duplicate. Only unified-login (``file:``) ``xai_cli`` events inside the
    covered window go; direct xAI logins and events in a hole stay.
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
        ts_ms = int(row.ts.timestamp() * 1000)
        in_hole = any(in_holes(ts_ms, w.holes) for w in coverage.healthy.values())
        if not in_hole and _is_unified_sidecar_payload(row.payload_json):
            session.delete(row)
            retired += 1
    return retired


def _is_unified_sidecar_payload(payload_json: str | None) -> bool:
    """Whether a held event is the sidecar copy of a unified-login Grok request."""
    try:
        payload = json.loads(payload_json) if payload_json else {}
    except (TypeError, ValueError):
        return False
    if not isinstance(payload, dict):
        return False
    origin = payload.get("credential_origin")
    return (
        payload.get("source_app") == XAI_CLI
        and isinstance(origin, str)
        and origin.startswith("file:")
    )
