"""Which OpenCode usage the console log already covers.

The console request log and the sidecar's local events (Hermes, the OpenCode CLI) describe the same
requests. While the console is the source for an account, the sidecar's copies of that account's
requests must not be counted as well. An event with no account of its own (Hermes names none) is
covered only when every OpenCode account the server knows of is read from the console, because
until then it might belong to one that is not.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from sqlmodel import Session, col, select

from app.models.db import CredentialSource, OpenCodeConsoleState, PendingUsageEvent, ProviderConfig
from app.services.account_identity import canonical_account_id

PROVIDER_ID = "opencode"
# Source id of the events the console collector writes (a sidecar may not claim it).
CONSOLE_SIDECAR_ID = "opencode-console"
# A console account that has not read cleanly for this long no longer supersedes the sidecar.
FRESH_SECONDS = 2 * 24 * 3600
_GOOD_OUTCOMES = frozenset({"ok", "truncated"})


@dataclass(frozen=True)
class Coverage:
    # account id -> start (epoch ms) of the window the console has covered for it
    healthy: dict[str, int] = field(default_factory=dict)
    all_covered: bool = False

    def covers(self, account_id: str, ts_ms: int, *, account_known: bool) -> bool:
        """Whether an event at ``ts_ms`` is already in the console log."""
        if account_known:
            since = self.healthy.get(canonical_account_id(account_id))
            return since is not None and ts_ms >= since
        return self.all_covered and ts_ms >= max(self.healthy.values())


def console_coverage(session: Session, *, now: float | None = None) -> Coverage:
    cutoff = (time.time() if now is None else now) - FRESH_SECONDS
    healthy = {
        canonical_account_id(row.account_id): row.covered_since_ms
        for row in session.exec(select(OpenCodeConsoleState)).all()
        if row.last_outcome in _GOOD_OUTCOMES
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

    since = datetime.fromtimestamp(max(coverage.healthy.values()) / 1000, tz=UTC)
    rows = session.exec(
        select(PendingUsageEvent).where(
            PendingUsageEvent.provider_id == PROVIDER_ID,
            col(PendingUsageEvent.ts) >= since,
        )
    ).all()
    for row in rows:
        session.delete(row)
    return len(rows)
