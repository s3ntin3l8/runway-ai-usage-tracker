"""Parse Hermes Agent SQLite databases into UsageEventPush records.

Hermes Agent stores sessions and usage in SQLite databases (WAL mode).
Default profile lives in ``~/.hermes/state.db``, and named profiles live in
``~/.hermes/profiles/<profile_name>/state.db`` (e.g. ``profiles/review-bot/state.db``).

Usage accounting is recorded in two tables:
  - ``sessions``: session metadata (id, cwd, git_branch, profile_name, started_at, etc.)
  - ``session_model_usage``: multi-model / task breakdown:
      - (session_id, model, billing_provider, billing_base_url, billing_mode, task) PK
      - api_call_count, input_tokens, output_tokens, cache_read_tokens,
        cache_write_tokens, reasoning_tokens, estimated_cost_usd, actual_cost_usd,
        first_seen, last_seen

Provider resolution lives in ``hermes_providers`` and the watermark log in
``hermes_watermark``. This module keeps the parser, which is what a test
patches when it replaces a watermark helper on this module.

A patch on this module intercepts the parser for a name the parser
calls from here, for example ``_append_hermes_watermark``,
``_live_slice_suffixes``, ``WATERMARK_COMPACT_MIN_LINES`` or
``resolve_hermes_provider_and_canonical``.
Calls between the helpers resolve in ``hermes_providers`` and
``hermes_watermark``, so patching ``map_hermes_canonical`` or
``_HERMES_CANONICAL_MAP`` here does not change
``resolve_hermes_provider_and_canonical``.

Because ``session_model_usage`` accumulates tokens over the lifetime of a task
slice, this extractor tracks incremental deltas using a local watermark state
file so ongoing sessions emit only fresh tokens per cycle without duplicate
drops or double-counting. A delta is committed only once its event is confirmed
(``hermes_attempts.confirm_hermes_events``).
"""

from __future__ import annotations

import hashlib
import json
import logging
import sqlite3
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

# Allow importing from app/ when running from the repo root.
_REPO_ROOT = Path(__file__).resolve().parents[3]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from app.core.source_apps import HERMES  # noqa: E402
from app.models.schemas import UsageEventPush  # noqa: E402
from app.services.model_normalization import normalize_gemini_model  # noqa: E402
from scripts.sidecar_pkg.sqlite_cursor import CursorReadError, iter_cursor  # noqa: E402

logger = logging.getLogger("runway.sidecar.hermes")

# Re-exported for sidecar.py, repair scripts and tests. The parser calls
# resolve_hermes_provider_and_canonical and the watermark helpers through
# this module, so a patch of those names here still wins. The other names
# are the public surface; the helpers call them in their own modules, so a
# patch of them here does not.
SIDE_TASK_ROUTE_HOLD_SECONDS = 120


def opencode_tier(
    target_provider_id: str,
    billing_provider: str,
    session_billing_provider: str,
    base_url: str,
) -> str | None:
    """``opencode-go`` / ``opencode-zen`` for a call the resolver put on the ``opencode`` provider.

    Read the way the resolver reads the row: the billing provider, else the session's, else the
    endpoint (``/zen/go`` is the Go plan, any other ``/zen`` path is Zen). ``None`` when the row
    does not say, which the server treats as Go.
    """
    if target_provider_id != "opencode":
        return None
    bp = (billing_provider or "").strip().lower()
    if bp in _GENERIC_BILLING:
        bp = (session_billing_provider or "").strip().lower()
    if bp in ("opencode-go", "opencode-zen"):
        return bp
    url = (base_url or "").strip().lower()
    if "/zen/go" in url:
        return "opencode-go"
    if "/zen" in url:
        return "opencode-zen"
    return None


__all__ = [
    "_HERMES_CANONICAL_MAP",
    "_discover_hermes_db_paths",
    "_is_free_model",
    "_split_legacy_watermark_key",
    "_url_host_matches",
    "map_hermes_canonical",
    "map_hermes_provider_id",
    "parse_hermes_events",
    "parse_hermes_session_names",
    "resolve_hermes_provider_and_canonical",
]

from scripts.sidecar_pkg import hermes_attempts
from scripts.sidecar_pkg.hermes_providers import (
    _GENERIC_BILLING,
    _HERMES_CANONICAL_MAP,
    HermesRoute,
    SiblingRoutes,
    _is_free_model,
    _url_host_matches,
    find_hermes_sibling_route,
    map_hermes_canonical,
    map_hermes_provider_id,
    resolve_hermes_provider_and_canonical,
)
from scripts.sidecar_pkg.hermes_watermark import (
    WATERMARK_COMPACT_MIN_LINES,
    WATERMARK_PRUNE_IDLE_DAYS,
    WatermarkChanges,
    _append_hermes_watermark,
    _compact_hermes_watermark,
    _default_watermark_state_path,
    _discover_hermes_db_paths,
    _hermes_slice_suffix,
    _legacy_migration_marker_path,
    _legacy_watermark_state_path,
    _live_slice_suffixes,
    _load_hermes_watermark,
    _migrate_legacy_watermark,
    _multi_route_groups,
    _prune_stale_watermark_slices,
    _route_group,
    _split_legacy_watermark_key,
)


def _resolve_row_route(row: sqlite3.Row, model: str, sibling: HermesRoute | None) -> dict[str, Any]:
    """Resolve provider and tier using one route, with the original session fallback."""
    if sibling is not None:
        provider, url, mode = sibling
        session_provider = session_url = session_model = ""
    else:
        provider = row["billing_provider"] or ""
        url = row["billing_base_url"] or ""
        mode = row["session_billing_mode"] or ""
        session_provider = row["session_billing_provider"] or ""
        session_url = row["session_billing_base_url"] or ""
        session_model = row["session_model"] or ""
    provider_id, canonical = resolve_hermes_provider_and_canonical(
        provider, url, model, session_provider, session_url, session_model, mode
    )
    if canonical is not None:
        provider_id = canonical[0]
    return {
        "provider_id": provider_id,
        "canonical": canonical,
        "raw_provider_id": opencode_tier(
            provider_id, provider, session_provider, url or session_url
        ),
    }


def _event_account(
    route: dict[str, Any], account_id: str, canonical_hints: dict[str, dict[str, str]]
) -> tuple[str, str | None]:
    canonical = route["canonical"]
    if canonical is None:
        return account_id, None
    provider_id, account_override = canonical
    if account_override is not None:
        return account_override, "tag"
    hint = canonical_hints.get(provider_id, {}).get(f"provider:{provider_id}")
    if not hint and provider_id == "opencode-free":
        hint = canonical_hints.get("opencode", {}).get("provider:opencode")
    return (hint, "tag") if hint else ("default", "default")


def parse_hermes_events(
    db_paths: list[Path],
    account_id: str,
    since: datetime,
    canonical_hints: dict[str, dict[str, str]] | None = None,
    state_file: Path | None = None,
) -> list[UsageEventPush]:
    """Extract UsageEventPush records from Hermes SQLite database files.

    The deltas are only recorded as pending: the caller confirms the events the
    server took with ``hermes_attempts.confirm_hermes_events``, and the others
    are returned again by the next call.

    Args:
        db_paths: List of paths to Hermes state.db SQLite files.
        account_id: Fallback account ID (e.g. 'default' or operator email).
        since: Cutoff for new rows, except held rows and pending deltas.
        canonical_hints: Optional {canonical_provider_id: {origin: account_id}} map.
        state_file: Optional path to the watermark log tracking slice token watermarks.
    """
    # Note on watermark scoping & bounding: hermes_watermark.jsonl stores token
    # and call high-water marks scoped per account_id and (resolved_db_path,
    # profile, session, model, provider, base_url, mode, task) slice. The
    # database path is stored once per database, and the file is an append-only
    # log: a cycle appends the slices that changed instead of rewriting the
    # whole state, so the bytes written per day no longer grow with the file.
    # Each slice records 'last_seen', and a slice is forgotten once it has been
    # idle for WATERMARK_PRUNE_IDLE_DAYS and its source is provably dead:
    # either its database file is gone, or its row is gone from a database that
    # is still there (see _prune_stale_watermark_slices).
    state_path = state_file or _default_watermark_state_path()
    watermark_state, log_lines = _load_hermes_watermark(state_path)
    if not state_path.exists() and not _legacy_migration_marker_path(state_path).exists():
        # The legacy flat file: read it once and write it in the new format.
        # It is left on disk afterwards, so a reverted sidecar still finds
        # it, and the marker records the read so that a deleted log is not
        # refilled with the legacy baseline.
        legacy_path = _legacy_watermark_state_path(state_path)
        if legacy_path.exists():
            watermark_state = _migrate_legacy_watermark(
                legacy_path,
                state_path,
                account_id=account_id,
                live_paths=[str(path.resolve()) for path in db_paths],
            )
            log_lines = len(watermark_state)

    # The slices whose row is still in the database, per database. A slice
    # whose row is gone can never advance again, so its mark is dead weight
    # once the session has been quiet for long enough (#958).
    live_slices: dict[str, set[str]] = {}

    # The marks that changed, staged per database and committed only when a
    # database was read to the end: a failed cursor must not commit deltas
    # for a partial scan.
    state_updates: dict[str, dict[str, dict[str, Any]]] = {}

    since_epoch = since.timestamp()
    hold_cutoff = datetime.now(UTC).timestamp() - SIDE_TASK_ROUTE_HOLD_SECONDS
    events: list[UsageEventPush] = []
    # (event id, database, slice) of every emitted event, and the ids among
    # them that this call saw for the first time.
    emitted: list[tuple[str, str, str]] = []
    fresh_ids: set[str] = set()

    for db_path in db_paths:
        if not db_path.exists():
            continue

        # Infer profile name from directory structure
        if db_path.parent.parent.name == "profiles":
            profile_name = db_path.parent.name
        else:
            profile_name = "default"

        uri_path = f"file:{db_path.resolve()}?mode=ro"
        try:
            conn = sqlite3.connect(uri_path, uri=True)
        except Exception as exc:
            logger.warning("Failed to query Hermes state DB at %s: %s", db_path, exc)
            continue

        event_start = len(events)
        db_updates: dict[str, dict[str, Any]] = {}
        db_emitted: list[tuple[str, str, str]] = []
        db_fresh: set[str] = set()
        db_key = str(db_path.resolve())
        # Pending and held rows must be read even when they fall behind ``since``.
        marks = watermark_state.get(db_key, {}).get(account_id, {})
        revisit = [
            float(segment["ts"])
            for mark in marks.values()
            for segment in mark.get("pending", [])
            if not segment.get("done")
        ]
        revisit.extend(float(mark["held_at"]) for mark in marks.values() if "held_at" in mark)
        query_since = min([since_epoch, *(ts - 1 for ts in revisit)])
        sibling_routes: SiblingRoutes = {}
        try:
            conn.row_factory = sqlite3.Row
            try:
                cur = conn.cursor()
                # One snapshot for the route listing and the usage rows: a route
                # that appeared between the two would go unnoticed.
                cur.execute("BEGIN")
                # Check whether session_model_usage table exists
                tbl_check = cur.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='session_model_usage'"
                ).fetchone()
                if not tbl_check:
                    continue

                multi_route = _multi_route_groups(
                    conn,
                    profile_name,
                    [key for slices in watermark_state.get(db_key, {}).values() for key in slices],
                )

                query = """
                    SELECT
                        smu.session_id,
                        smu.model,
                        smu.billing_provider,
                        smu.billing_base_url,
                        smu.billing_mode,
                        smu.task,
                        smu.api_call_count,
                        smu.input_tokens,
                        smu.output_tokens,
                        smu.cache_read_tokens,
                        smu.cache_write_tokens,
                        smu.reasoning_tokens,
                        smu.estimated_cost_usd,
                        smu.actual_cost_usd,
                        smu.first_seen,
                        smu.last_seen,
                        s.cwd,
                        s.git_branch,
                        s.source,
                        COALESCE(s.profile_name, ?) as profile_name,
                        s.billing_provider as session_billing_provider,
                        s.billing_base_url as session_billing_base_url,
                        s.billing_mode as session_billing_mode,
                        s.model as session_model
                    FROM session_model_usage smu
                    LEFT JOIN sessions s ON smu.session_id = s.id
                    WHERE MAX(COALESCE(smu.last_seen, 0), COALESCE(smu.first_seen, 0)) > ?
                       OR (smu.last_seen IS NULL AND smu.first_seen IS NULL)
                    ORDER BY MAX(COALESCE(smu.last_seen, 0), COALESCE(smu.first_seen, 0)) ASC
                """
                rows = iter_cursor(cur.execute(query, (profile_name, query_since)))
            except Exception as exc:
                logger.warning("Failed to query Hermes state DB at %s: %s", db_path, exc)
                continue

            try:
                for row in rows:
                    session_id = row["session_id"]
                    model = row["model"] or "unknown"
                    billing_provider = row["billing_provider"] or ""
                    billing_base_url = row["billing_base_url"] or ""
                    billing_mode = row["billing_mode"] or ""
                    task = row["task"] or ""

                    raw_last_seen = row["last_seen"]
                    raw_first_seen = row["first_seen"]
                    if raw_last_seen is None and raw_first_seen is None:
                        logger.warning(
                            "Hermes session_model_usage row for session %s has both last_seen and first_seen NULL; skipping",
                            session_id,
                        )
                        continue

                    last_seen = float(
                        max(
                            raw_last_seen if raw_last_seen is not None else 0.0,
                            raw_first_seen if raw_first_seen is not None else 0.0,
                        )
                    )
                    curr_calls = int(row["api_call_count"] or 0)
                    curr_in = int(row["input_tokens"] or 0)
                    curr_out = int(row["output_tokens"] or 0)
                    curr_cache_read = int(row["cache_read_tokens"] or 0)
                    curr_cache_write = int(row["cache_write_tokens"] or 0)
                    curr_reasoning = int(row["reasoning_tokens"] or 0)

                    actual_cost = row["actual_cost_usd"]
                    est_cost = row["estimated_cost_usd"]
                    # Provider-supplied actual_cost_usd is authoritative; estimated fallback only when NULL
                    curr_cost = float(actual_cost if actual_cost is not None else (est_cost or 0.0))

                    # The watermark key identifies this slice within the DB per
                    # account (including billing_base_url and billing_mode).
                    # The database path is stored once per database, the
                    # account once per account, and the slice identity is what
                    # is left of the old flat key.
                    slice_key = _hermes_slice_suffix(
                        profile_name,
                        session_id,
                        model,
                        billing_provider,
                        billing_base_url,
                        billing_mode,
                        task,
                    )
                    staged = db_updates.get(account_id, {}).get(slice_key)
                    stored = (
                        staged
                        if staged is not None
                        else watermark_state.get(db_key, {}).get(account_id, {}).get(slice_key, {})
                    )
                    segments = stored.get("pending", [])
                    held = "held_at" in stored
                    # Guard against rows included only by the widened query.
                    if (
                        last_seen <= since_epoch
                        and not held
                        and all(seg.get("done") for seg in segments)
                    ):
                        continue

                    empty_route = not (billing_provider.strip() or billing_base_url.strip())
                    sibling = (
                        find_hermes_sibling_route(
                            conn, sibling_routes, session_id, row["model"] or ""
                        )
                        if empty_route
                        else None
                    )
                    if (
                        empty_route
                        and task
                        and sibling is None
                        and not segments
                        and raw_first_seen is not None
                        and raw_first_seen > hold_cutoff
                    ):
                        if not held or stored["held_at"] != last_seen:
                            db_updates.setdefault(account_id, {})[slice_key] = {
                                **stored,
                                "held_at": last_seen,
                                "last_seen": last_seen,
                            }
                        continue

                    base = {
                        key: value
                        for key, value in stored.items()
                        if key not in ("pending", "held_at")
                    }
                    if held:
                        db_updates.setdefault(account_id, {})[slice_key] = base
                    # Unconfirmed segments retain their original route and counters.
                    prev = base
                    deltas: list[tuple[dict[str, Any], dict[str, Any]]] = []
                    for segment in segments:
                        if not segment.get("done") and staged is None:
                            deltas.append((segment, prev))
                        prev = segment["mark"]

                    prev_in = int(prev.get("input_tokens", 0))
                    prev_out = int(prev.get("output_tokens", 0))
                    prev_cache_read = int(prev.get("cache_read_tokens", 0))
                    prev_cache_write = int(prev.get("cache_write_tokens", 0))
                    prev_reasoning = int(prev.get("reasoning_tokens", 0))
                    prev_cost = float(prev.get("cost_usd", 0.0))
                    prev_calls = int(prev.get("api_call_count", 0))

                    has_tokens = (
                        curr_in > prev_in
                        or curr_out > prev_out
                        or curr_cache_read > prev_cache_read
                        or curr_cache_write > prev_cache_write
                        or curr_reasoning > prev_reasoning
                    )
                    has_cost = curr_cost > prev_cost
                    is_new_calls = curr_calls > 0 and curr_calls > prev_calls

                    if has_tokens or has_cost or is_new_calls:
                        # Monotonic event ID incorporating slice call count and emission sequence
                        emission_seq = int(prev.get("emission_seq", 0)) + 1
                        task_slug = task if task else "main"
                        event_id = f"hermes|{profile_name}|{session_id}|{model}|{task_slug}|c{curr_calls}s{emission_seq}"
                        # Each billing route counts its calls on its own, so two can
                        # reach the same numbers. Hashed: a base URL can carry secrets.
                        if _route_group(slice_key) in multi_route:
                            raw_route = json.dumps(
                                [billing_provider, billing_base_url, billing_mode]
                            )
                            event_id += f"|r{hashlib.sha256(raw_route.encode()).hexdigest()[:12]}"
                        # The watermark moves monotonically.
                        reached = {
                            "input_tokens": max(curr_in, prev_in),
                            "output_tokens": max(curr_out, prev_out),
                            "cache_read_tokens": max(curr_cache_read, prev_cache_read),
                            "cache_write_tokens": max(curr_cache_write, prev_cache_write),
                            "reasoning_tokens": max(curr_reasoning, prev_reasoning),
                            "cost_usd": max(curr_cost, prev_cost),
                            "api_call_count": max(curr_calls, prev_calls),
                            "emission_seq": emission_seq,
                            "last_seen": max(last_seen, float(prev.get("last_seen", 0.0))),
                        }
                        segment = {
                            "event_id": event_id,
                            "ts": last_seen,
                            "mark": reached,
                            **_resolve_row_route(row, model, sibling),
                        }
                        deltas.append((segment, prev))
                        db_fresh.add(event_id)
                        db_updates.setdefault(account_id, {})[slice_key] = {
                            **base,
                            # Pruning goes by the newest usage, confirmed or not.
                            "last_seen": reached["last_seen"],
                            "pending": [*segments, segment],
                        }

                    for segment, before in deltas:
                        event_id = segment["event_id"]
                        event_ts = segment["ts"]
                        after = segment["mark"]
                        # Legacy segments predate persisted routes and use the original fallback.
                        route = (
                            segment
                            if "provider_id" in segment
                            else _resolve_row_route(row, model, None)
                        )
                        target_provider_id = route["provider_id"]
                        event_account_id, event_account_source = _event_account(
                            route, account_id, canonical_hints or {}
                        )
                        try:
                            ts = datetime.fromtimestamp(event_ts, tz=UTC)
                        except Exception:
                            continue
                        delta = {
                            key: max(0, after.get(key, 0) - before.get(key, 0))
                            for key in (
                                "input_tokens",
                                "output_tokens",
                                "cache_read_tokens",
                                "cache_write_tokens",
                                "reasoning_tokens",
                                "cost_usd",
                            )
                        }
                        db_emitted.append((event_id, db_key, slice_key))
                        events.append(
                            UsageEventPush(
                                provider_id=target_provider_id,
                                source_app=HERMES,
                                account_id=event_account_id,
                                account_source=event_account_source,
                                event_id=event_id,
                                ts=ts.isoformat(),
                                # Only the Gemini pricing rows are keyed on the versioned bucket
                                # (flash-2.5, ...), so a raw id would miss the lookup; other
                                # providers (OpenCode, Antigravity) price on the raw model id.
                                # The raw id stays in event_id so the idempotency key is stable.
                                model_id=(
                                    normalize_gemini_model(model)
                                    if target_provider_id == "gemini"
                                    else model
                                ),
                                # The OpenCode tier (go / zen) the call billed to: the server tells a
                                # request the Go console log lists from one it never will.
                                raw_provider_id=route["raw_provider_id"],
                                session_id=session_id,
                                subagent_type=task or None,
                                cwd=row["cwd"] or None,
                                git_branch=row["git_branch"] or None,
                                tokens_input=delta["input_tokens"],
                                # Hermes stores the provider's output count, which includes
                                # reasoning (agent/usage_pricing.py; its Gemini adapter adds
                                # thoughts into completion_tokens, older ones reported no
                                # reasoning). Buckets are disjoint. The watermark keeps the
                                # raw cumulative counters.
                                tokens_output=max(
                                    0, delta["output_tokens"] - delta["reasoning_tokens"]
                                ),
                                tokens_cache_read=delta["cache_read_tokens"],
                                tokens_cache_create=delta["cache_write_tokens"],
                                tokens_reasoning=delta["reasoning_tokens"],
                                reasoning_split=True,
                                cost_usd=delta["cost_usd"] if delta["cost_usd"] > 0 else None,
                                entrypoint=(
                                    f"hermes-{row['source']}"
                                    if row["source"] and row["source"] != "api_server"
                                    else "hermes"
                                ),
                                kind="message",
                            )
                        )
            except (CursorReadError, sqlite3.Error) as exc:
                del events[event_start:]
                logger.warning("Failed to query Hermes state DB at %s: %s", db_path, exc)
                continue

            # The rows that are still there are the slices that can still
            # advance. A database whose rows cannot be listed is left out, so
            # that its slices keep their marks.
            live = _live_slice_suffixes(conn, profile_name)
            if live is not None:
                live_slices[db_key] = live

            # A failed cursor must not commit deltas for a partial DB scan.
            for account, slices in db_updates.items():
                watermark_state.setdefault(db_key, {}).setdefault(account, {}).update(slices)
                state_updates.setdefault(db_key, {}).setdefault(account, {}).update(slices)
            emitted.extend(db_emitted)
            fresh_ids |= db_fresh
        finally:
            conn.close()

    # Forget the slices that can no longer move. This runs on every cycle,
    # not only when something changed: a cycle that emits nothing can still
    # shrink the file, and the shrink has to be written out or the next cycle
    # would put the pruned slices back.
    pruned = _prune_stale_watermark_slices(
        watermark_state,
        idle_cutoff=datetime.now(UTC).timestamp() - WATERMARK_PRUNE_IDLE_DAYS * 86400,
        live_slices=live_slices,
    )
    if pruned:
        logger.info("Pruned %d stale Hermes watermark slice(s) from %s", len(pruned), state_path)

    # The slices that changed are appended to the log. A forgotten slice is
    # appended as a null, so the log says it is gone.
    changes: WatermarkChanges = {}
    for db_key, accounts in state_updates.items():
        for account, slices in accounts.items():
            changes.setdefault(db_key, {}).setdefault(account, {}).update(slices)
    for db_key, account, slice_key in pruned:
        changes.setdefault(db_key, {}).setdefault(account, {})[slice_key] = None

    appended = _append_hermes_watermark(state_path, changes) if changes else 0
    if changes and not appended:
        # Without a durable hold, even an unrelated Hermes event could advance
        # the cutoff past the held row. Keep this cycle's cutoff in place.
        if any(
            "held_at" in mark
            for accounts in state_updates.values()
            for slices in accounts.values()
            for mark in slices.values()
        ):
            return []
        # A delta that could not be written down must not be sent: after a
        # lost response it would come back grown, under a new id, and the
        # server would count the first part twice.
        events = [event for event in events if event.event_id not in fresh_ids]
        emitted = [entry for entry in emitted if entry[0] not in fresh_ids]
    for event_id, db_key, slice_key in emitted:
        hermes_attempts.register(event_id, state_path, db_key, account_id, slice_key)

    if changes:
        # The log grows by one line per changed database per cycle. Once it
        # holds more lines than the state it carries, the state is the
        # cheaper file to write, so the log is folded back into it.
        live_slices_count = sum(
            len(slices) for accounts in watermark_state.values() for slices in accounts.values()
        )
        if log_lines + appended > max(WATERMARK_COMPACT_MIN_LINES, live_slices_count):
            _compact_hermes_watermark(state_path, watermark_state)

    return events


def _gateway_scope(source: str, session_key: str, generation: int | None) -> str:
    """The ``x-opencode-session`` value Hermes sends for a gateway conversation.

    ``gwk_`` + the first 24 hex characters of ``sha256("<source>|<session_key>|<generation>")``
    (upstream ``declared_conversation_scope``); the generation is the conversation's boundary
    counter in ``conversation_generations``, empty when it has no row. Checked against a real
    gateway ``state.db``: an ``api_server`` session with no generation row hashes with the empty
    generation.
    """
    tail = "" if generation is None else str(generation)
    digest = hashlib.sha256(f"{source}|{session_key}|{tail}".encode()).hexdigest()
    return f"gwk_{digest[:24]}"


def _is_fork_child(
    source: str, model_config: str | None, parent_id: str | None, *, include_reset: bool = False
) -> bool:
    """Hermes's ``is_explicit_fork_child``: a ``tool`` session, or one whose ``model_config``
    names its parent in ``_branched_from`` / ``_delegate_from`` (also ``_reset_from`` with
    ``include_reset``, which only the compression-lineage walk uses). An orphan with no parent
    is a fork child when it still carries any marker. Such a session keeps its own id as its
    scope and never joins its parent's conversation."""
    if source == "tool":
        return True
    if not model_config:
        return False
    try:
        config = json.loads(model_config)
    except (TypeError, ValueError):
        return False
    if not isinstance(config, dict):
        return False
    markers = [config.get("_branched_from"), config.get("_delegate_from")]
    if include_reset:
        markers.append(config.get("_reset_from"))
    if not parent_id:
        return any(marker is not None for marker in markers)
    return parent_id in markers


def _lineage_root(
    session_id: str, links: dict[str, tuple[str | None, bool, bool, str | None]]
) -> str:
    """Follow the compression lineage to its root (cycle-safe).

    ``links`` maps a session id to ``(parent id, is fork child, is fork or reset child,
    end_reason)``. A hop counts only when the child is not a fork or reset child and its parent ended by ``compression``, like Hermes's
    ``get_compression_lineage``."""
    seen = {session_id}
    current = session_id
    while True:
        parent, _, is_fork, _ = links.get(current, (None, False, False, None))
        if not parent or parent in seen or parent not in links:
            return current
        if is_fork or links[parent][3] != "compression":
            return current
        seen.add(parent)
        current = parent


def parse_hermes_session_names(db_paths: list[Path]) -> list[dict] | None:
    """Titles of the Hermes sessions the usage extractor reports events for.

    One ``generated`` record per (provider id, session): a session's usage is retagged
    per slice (``opencode``, ``xai``, ``hermes-<name>``, ...), so its events and therefore
    its name live under every provider id the same resolver gives its slices. Only the
    ``sessions.title`` column is read, never a message. Read-only, like the event
    extraction. ``None`` means a database could not be read (locked or unreadable), which
    a caller must not treat as "scanned"; ``[]`` means a successful read with nothing to
    report. A blank title yields no record, so the dashboard keeps its own fallback.

    The OpenCode console names a request by the ``x-opencode-session`` Hermes sent, which is
    not the physical session id: for a gateway conversation (``sessions.session_key``) it is
    the ``gwk_`` scope of ``_gateway_scope``, otherwise the compression-lineage root. So each
    title is also reported under those ids; the most recently started session of a
    conversation or lineage supplies the title.
    """
    from scripts.sidecar_pkg import session_names

    records: list[dict] = []
    for db_path in db_paths:
        try:
            conn = sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True)
        except Exception:
            return None
        try:
            conn.row_factory = sqlite3.Row
            cur = conn.cursor()
            cur.execute("BEGIN")
            tables = {
                row[0]
                for row in cur.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' "
                    "AND name IN ('sessions', 'session_model_usage', 'conversation_generations')"
                )
            }
            if not {"sessions", "session_model_usage"} <= tables:
                continue
            columns = {info[1] for info in cur.execute("PRAGMA table_info(sessions)")}
            if "title" not in columns:
                continue
            key_column = "s.session_key" if "session_key" in columns else "NULL"
            parent_column = "s.parent_session_id" if "parent_session_id" in columns else "NULL"
            generations: dict[tuple[str, str], int] = {}
            if "conversation_generations" in tables:
                generations = {
                    (str(r[0]).strip(), str(r[1])): int(r[2])
                    for r in cur.execute(
                        "SELECT source, session_key, generation FROM conversation_generations"
                    )
                    if r[2] is not None and int(r[2]) > 0
                }

            def col(name: str) -> str:
                return name if name in columns else "NULL"

            links: dict[str, tuple[str | None, bool, bool, str | None]] = {}
            if "parent_session_id" in columns:
                for r in cur.execute(
                    f"SELECT id, parent_session_id, source, {col('model_config')}, "
                    f"{col('end_reason')} FROM sessions"
                ):
                    parent = r[1] or None
                    source = str(r[2] or "").strip()
                    links[str(r[0])] = (
                        parent,
                        _is_fork_child(source, r[3], parent),
                        _is_fork_child(source, r[3], parent, include_reset=True),
                        r[4],
                    )
            rows = cur.execute(
                f"""
                SELECT smu.session_id, smu.model, smu.billing_provider, smu.billing_base_url,
                       s.title, s.billing_provider AS session_billing_provider,
                       s.billing_base_url AS session_billing_base_url,
                       s.model AS session_model, s.billing_mode AS session_billing_mode,
                       s.source AS source, {key_column} AS session_key,
                       {parent_column} AS parent_session_id
                FROM session_model_usage smu
                JOIN sessions s ON s.id = smu.session_id
                WHERE s.title IS NOT NULL
                ORDER BY s.started_at, s.id
                """
            ).fetchall()
            # Later sessions overwrite earlier ones, so the newest title of a conversation
            # or lineage wins the shared ids.
            titles: dict[tuple[str, str], str] = {}
            sibling_routes: SiblingRoutes = {}
            for row in rows:
                title = str(row["title"]).strip()
                if not title:
                    continue
                session_id = row["session_id"]
                sibling = None
                if not (
                    (row["billing_provider"] or "").strip()
                    or (row["billing_base_url"] or "").strip()
                ):
                    sibling = find_hermes_sibling_route(
                        conn, sibling_routes, session_id, row["model"] or ""
                    )
                provider_id = _resolve_row_route(row, row["model"] or "", sibling)["provider_id"]
                ids = [session_id]
                session_key = str(row["session_key"] or "").strip()
                source = str(row["source"] or "").strip()
                # A fork/delegate/tool child keeps its own id as its scope upstream, so it must
                # not overwrite its parent's conversation or lineage ids.
                if not links.get(session_id, (None, False, False, None))[1]:
                    if session_key and source:
                        ids.append(
                            _gateway_scope(
                                source, session_key, generations.get((source, session_key))
                            )
                        )
                    elif not session_key:
                        root = _lineage_root(session_id, links)
                        if root != session_id:
                            ids.append(root)
                for known_id in ids:
                    titles[(provider_id, known_id)] = title
            for (provider_id, known_id), title in titles.items():
                records.append(
                    session_names.make_record(provider_id, known_id, title, "generated", HERMES)
                )
        except Exception:
            logger.debug("Hermes session titles unreadable: %s", db_path, exc_info=True)
            return None
        finally:
            conn.close()
    return records
