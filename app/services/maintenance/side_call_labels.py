"""Give Claude Code's side calls the project label of the session they ran in.

The sidecar captures the calls Claude Code's transcripts leave out (session
titles, summaries, prompt suggestions, quota checks, ...) from OpenTelemetry
(`scripts/sidecar_pkg/otel_receiver.py`). Those events name their session but no
working directory and no repository, so nothing on the event itself can be
turned into a label. The session's transcript events carry both.

**The rule:** a side call takes the label the session carried when the call was
made — the last labelled event at or before it, else the first one after it.
Only an event that shows where it ran (a `cwd` or a `project_ref`) is a source,
so an inherited label is never inherited again. A session with no such event
leaves its side calls unlabelled: a wrong project is worse than none.

One implementation, two callers, so they cannot disagree:

- `EventIngestor` runs it for the sessions a batch touched, in the batch's own
  transaction. That covers both orders — the side call after its session's first
  transcript event, and before it.
- The `side_call_project_labels` Data Health check runs it over the whole table,
  for the rows stored before the ingestor did.

Only `usage_events.project` is written. No rollup is keyed by project, so no
total moves and nothing derived needs a rebuild.
"""

from __future__ import annotations

from bisect import bisect_right
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import ColumnElement, and_, func, or_
from sqlalchemy import select as sa_select
from sqlmodel import Session, col, update

from app.models.db import UsageEvent
from app.services.maintenance.chunked_sql import chunked_update
from app.services.maintenance.duplicate_telemetry_events import TELEMETRY_PREFIX

#: The only provider the telemetry receiver reports.
SIDE_CALL_PROVIDER = "anthropic"

#: The first string after every one that starts with the prefix.
_PREFIX_END = TELEMETRY_PREFIX[:-1] + chr(ord(TELEMETRY_PREFIX[-1]) + 1)

#: How many rows one UPDATE statement carries.
_BATCH = 500

#: `(account_id, session_id)` of an Anthropic session.
SessionKey = tuple[str, str]


def side_call_filter() -> ColumnElement[bool]:
    """A telemetry side call: it never reports a directory or a repository."""
    return and_(
        col(UsageEvent.provider_id) == SIDE_CALL_PROVIDER,
        # `substr`, not a range: SQLite would take the range for an index scan over
        # every telemetry event, even where the session narrows it to a few rows.
        func.substr(col(UsageEvent.event_id), 1, len(TELEMETRY_PREFIX)) == TELEMETRY_PREFIX,
        col(UsageEvent.cwd).is_(None),
        col(UsageEvent.project_ref).is_(None),
    )


@dataclass
class SideCallLabelPlan:
    """The unlabelled side calls whose session names a project."""

    #: label -> the rows that take it.
    row_ids: dict[str, list[int]] = field(default_factory=dict)
    sessions: int = 0

    @property
    def total(self) -> int:
        return sum(len(ids) for ids in self.row_ids.values())


@dataclass
class SideCallLabelResult:
    """What the repair changed."""

    relabeled: int = 0
    sessions: int = 0


def _labels_for(
    session: Session, key: SessionKey, calls: list[tuple[int, datetime]]
) -> dict[int, str]:
    """The label each of one session's side calls takes; empty when none is known."""
    account_id, session_id = key
    labelled = (
        col(UsageEvent.provider_id) == SIDE_CALL_PROVIDER,
        col(UsageEvent.account_id) == account_id,
        col(UsageEvent.session_id) == session_id,
        func.coalesce(col(UsageEvent.project), "") != "",
        or_(col(UsageEvent.cwd).is_not(None), col(UsageEvent.project_ref).is_not(None)),
    )
    distinct = session.execute(sa_select(col(UsageEvent.project)).where(*labelled).distinct()).all()
    if not distinct:
        return {}
    if len(distinct) == 1:
        return {row_id: distinct[0][0] for row_id, _ in calls}
    # The session changed project: follow it through time.
    timeline = session.execute(
        sa_select(col(UsageEvent.ts), col(UsageEvent.project))
        .where(*labelled)
        .order_by(col(UsageEvent.ts), col(UsageEvent.id))
    ).all()
    stamps = [ts for ts, _ in timeline]
    return {row_id: timeline[max(bisect_right(stamps, ts) - 1, 0)][1] for row_id, ts in calls}


def plan_side_call_labels(
    session: Session, keys: Iterable[SessionKey] | None = None
) -> SideCallLabelPlan:
    """The unlabelled side calls and the label each should carry.

    `keys` limits the plan to those sessions; None plans the whole table.
    """
    stmt = sa_select(
        col(UsageEvent.id),
        col(UsageEvent.account_id),
        col(UsageEvent.session_id),
        col(UsageEvent.ts),
    ).where(
        side_call_filter(),
        col(UsageEvent.project).is_(None),
        col(UsageEvent.session_id).is_not(None),
    )
    if keys is None:
        # Here the range is wanted: without it this reads the whole provider.
        in_range = and_(
            col(UsageEvent.event_id) >= TELEMETRY_PREFIX, col(UsageEvent.event_id) < _PREFIX_END
        )
        rows = list(session.execute(stmt.where(in_range)).all())
    else:
        rows = [
            row
            for account_id, session_id in sorted(set(keys))
            for row in session.execute(
                stmt.where(
                    col(UsageEvent.account_id) == account_id,
                    col(UsageEvent.session_id) == session_id,
                )
            ).all()
        ]
    calls: dict[SessionKey, list[tuple[int, datetime]]] = defaultdict(list)
    for row_id, account_id, session_id, ts in rows:
        calls[(account_id, session_id)].append((row_id, ts))

    by_label: dict[str, list[int]] = defaultdict(list)
    sessions = 0
    for key in sorted(calls):
        labels = _labels_for(session, key, calls[key])
        sessions += bool(labels)
        for row_id, label in labels.items():
            by_label[label].append(row_id)
    return SideCallLabelPlan(row_ids=dict(by_label), sessions=sessions)


def label_side_calls(session: Session, keys: Iterable[SessionKey]) -> int:
    """Label the side calls of `keys` inside the caller's transaction (ingest)."""
    plan = plan_side_call_labels(session, keys)
    for label, row_ids in plan.row_ids.items():
        for start in range(0, len(row_ids), _BATCH):
            session.execute(
                update(UsageEvent)
                .where(col(UsageEvent.id).in_(row_ids[start : start + _BATCH]))
                .values(project=label)
            )
    return plan.total


def apply_side_call_labels(session: Session, plan: SideCallLabelPlan) -> SideCallLabelResult:
    """Write the planned labels in committed batches (the Data Health repair)."""
    relabeled = 0
    for label, row_ids in plan.row_ids.items():
        for start in range(0, len(row_ids), _BATCH):
            batch = row_ids[start : start + _BATCH]
            relabeled += chunked_update(
                session,
                UsageEvent,
                [col(UsageEvent.id).in_(batch)],
                {"project": label},
                batch_size=len(batch),
            )
    return SideCallLabelResult(relabeled=relabeled, sessions=plan.sessions)
