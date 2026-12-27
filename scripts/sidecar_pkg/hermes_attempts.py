"""Hermes deltas that were emitted but not yet accepted by the server.

A slice's mark in the watermark log holds the confirmed counters and, under
``pending``, one segment per delta emitted on top of them: its event id, its
timestamp and the counters it reaches. The segment is written before the push.
Until it is confirmed it is emitted again with the same id and the same delta,
so the server drops it if the first attempt did arrive, and later usage goes in
a further segment that does not overlap it (#1662).

This is not an extractor, so it stays out of ``event_extractors``.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import Any

from scripts.sidecar_pkg.hermes_watermark import (
    WatermarkChanges,
    _append_hermes_watermark,
    _load_hermes_watermark,
)

# event id -> the slices it was emitted from: (state file, database, account, slice).
_EMITTED: dict[str, set[tuple[Path, str, str, str]]] = {}


def register(event_id: str, state_path: Path, db_key: str, account: str, slice_key: str) -> None:
    """Remember where an emitted event came from, for :func:`confirm_hermes_events`."""
    _EMITTED.setdefault(event_id, set()).add((state_path, db_key, account, slice_key))


def _fold(mark: dict[str, Any], event_ids: set[str]) -> dict[str, Any]:
    """Mark the segments in ``event_ids`` confirmed and fold the leading ones in.

    A segment behind an unconfirmed one stays, flagged ``done``: the counters
    before it are not confirmed, so they cannot move past it yet.
    """
    pending = [
        {**segment, "done": True} if segment["event_id"] in event_ids else segment
        for segment in mark.get("pending", [])
    ]
    base = {key: value for key, value in mark.items() if key != "pending"}
    while pending and pending[0].get("done"):
        base = dict(pending.pop(0)["mark"])
    if pending:
        base["pending"] = pending
    return base


def confirm_hermes_events(event_ids: Iterable[Any]) -> None:
    """Commit the deltas of events the server accepted or that are durably queued.

    Ids that are not Hermes events are ignored. If the write fails the segments
    stay pending, and the next cycle sends the same events again.
    """
    confirmed: dict[Path, dict[tuple[str, str, str], set[str]]] = {}
    for event_id in event_ids:
        for state_path, db_key, account, slice_key in _EMITTED.pop(event_id, ()):
            slices = confirmed.setdefault(state_path, {})
            slices.setdefault((db_key, account, slice_key), set()).add(event_id)

    for state_path, slices in confirmed.items():
        state, _ = _load_hermes_watermark(state_path)
        changes: WatermarkChanges = {}
        for (db_key, account, slice_key), ids in slices.items():
            mark = state.get(db_key, {}).get(account, {}).get(slice_key)
            if mark:
                changes.setdefault(db_key, {}).setdefault(account, {})[slice_key] = _fold(mark, ids)
        if changes:
            _append_hermes_watermark(state_path, changes)
