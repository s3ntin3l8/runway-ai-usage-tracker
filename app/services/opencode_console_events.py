"""Usage events from the OpenCode console's per-request log.

Each OpenCode account's console lists the inference requests made with that account (Hermes,
the OpenCode CLI, any client), so an event read here belongs to that account without inference.
That is what the sidecar cannot offer: neither Hermes nor OpenCode records which pooled key served
a call.

``GET /console/api/request-logs`` takes the console session cookies plus ``x-org-id``; ``since``
(epoch ms), an optional ``until`` (epoch ms, used by the backfill), ``category=inference``,
``limit`` (at most 100), an optional ``userID`` and ``cursor`` (the previous page's
``nextCursor``). It answers newest first with ``{items, nextCursor,
retentionDays}``; the log keeps 30 days.

The pure mapping (:func:`event_from_item`) and the paging are separate from the loop so they can be
tested with recorded payloads. Every event id derives from the request id, so reading a request
twice is harmless: the ingest dedup absorbs it.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx
from sqlalchemy import or_
from sqlmodel import Session, col, select

from app.core.db import engine
from app.core.source_apps import HERMES, OPENCODE
from app.core.utils import scrub_log
from app.models.db import OpenCodeConsoleState, UsageEvent
from app.models.schemas import UsageEventPush
from app.services import opencode_console_coverage as coverage_mod
from app.services.account_identity import canonical_account_id
from app.services.event_ingestor import EventIngestor

logger = logging.getLogger(__name__)

CONSOLE_SIDECAR_ID = coverage_mod.CONSOLE_SIDECAR_ID
ACCOUNT_SOURCE = "console"
PROVIDER_ID = "opencode"
EVENT_ID_PREFIX = coverage_mod.EVENT_ID_PREFIX

_BASE_URL = "https://opencode.ai/console/api"
PAGE_SIZE = 100  # the endpoint answers 400 above this
MAX_PAGES = 300  # 30 000 requests in one cycle; the log keeps 30 days
RETENTION_MS = 30 * 24 * 3600 * 1000
# A request that was still running when an earlier cycle read the log is read again.
OVERLAP_MS = 10 * 60 * 1000
# A request unfinished for this long is abandoned; it no longer holds the high-water mark back.
ABANDONED_MS = 60 * 60 * 1000
_EFFORTS = frozenset({"low", "medium", "high", "xhigh", "max"})


@dataclass
class CycleReport:
    outcome: str = "never_run"
    events: int = 0
    inserted: int = 0
    pages: int = 0
    capped: bool = False


def _int(value: Any) -> int:
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def _ms_to_iso(value: Any) -> str | None:
    try:
        return datetime.fromtimestamp(int(value) / 1000, tz=UTC).isoformat()
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def is_in_flight(item: dict[str, Any]) -> bool:
    """A request the console has not finished yet: its tokens and cost are not final."""
    return not item.get("finishedAt")


def source_app_for(user_agent: Any) -> str:
    return HERMES if isinstance(user_agent, str) and "hermes" in user_agent.lower() else OPENCODE


def event_from_item(item: dict[str, Any], account_id: str) -> UsageEventPush | None:
    """One console request as a usage event, or ``None`` when it carries none.

    Only the Go product counts toward the Go subscription this provider tracks. A failed request
    becomes an ``error`` event, as the sidecar does for OpenCode's own failed messages, so it
    cannot inflate token or cost totals.
    """
    if item.get("product") != "go":
        return None
    request_id = item.get("requestID") or item.get("id")
    ts = _ms_to_iso(item.get("finishedAt") or item.get("startedAt"))
    if not isinstance(request_id, str) or not request_id or ts is None:
        return None
    effort = item.get("reasoningEffort")
    common: dict[str, Any] = {
        "provider_id": PROVIDER_ID,
        "source_app": source_app_for(item.get("userAgent")),
        "account_id": account_id,
        "account_source": ACCOUNT_SOURCE,
        "event_id": f"{EVENT_ID_PREFIX}{request_id}",
        "ts": ts,
        "model_id": str(item.get("model") or item.get("requestedModel") or "unknown"),
        "session_id": item.get("sessionID") or None,
        "raw_provider_id": "opencode-go",
    }
    if item.get("outcome") != "succeeded":
        reason = item.get("errorCode") or item.get("statusCode") or item.get("outcome")
        return UsageEventPush(**common, kind="error", error_reason=str(reason or "error"))
    cost = item.get("cost")
    finish = item.get("finish")
    duration = item.get("durationMs")
    # The log's outputTokens includes reasoningTokens, and usage event buckets are disjoint.
    # Evidence: 130,598 of 130,600 real rows (deepseek-v4.1-flash) have a ``cost`` equal to the
    # list rates, full or half, with output billed once; adding reasoning on top matches 1,937
    # of the 116,269 that have any. Other models rest on the console's own provider
    # normalisers (anomalyco/opencode at v1.19.6,
    # packages/console/app/src/routes/zen/util/provider/): openai.ts, openai-compatible.ts and
    # google.ts store inclusive outputTokens, anthropic.ts leaves reasoningTokens undefined.
    # openai.ts subtracted reasoning up to v1.14.42, older than the log's 30-day retention.
    # A row with more reasoning than output cannot be inclusive: left as is.
    output = _int(item.get("outputTokens"))
    reasoning = _int(item.get("reasoningTokens"))
    if reasoning <= output:
        output -= reasoning
    return UsageEventPush(
        **common,
        tokens_input=_int(item.get("inputTokens")),
        tokens_output=output,
        tokens_cache_read=_int(item.get("cacheReadTokens")),
        tokens_cache_create=_int(item.get("cacheWriteTokens")),
        tokens_reasoning=reasoning,
        # Never lowered again by the reasoning_double_count repair.
        reasoning_split=True,
        cost_usd=float(cost) if isinstance(cost, int | float) else None,
        effort=effort if effort in _EFFORTS else None,
        latency_ms=_int(duration) if duration is not None else None,
        stop_reason=finish.get("reason") if isinstance(finish, dict) else None,
        kind="message",
    )


def events_from_items(
    items: list[dict[str, Any]], account_id: str, *, now_ms: int | None = None
) -> tuple[list[UsageEventPush], int | None]:
    """Events for the finished requests, and the new high-water mark (epoch ms).

    The mark stops below the oldest request still running, so the next cycle reads it again once
    it has finished.
    """
    events: list[UsageEventPush] = []
    newest = 0
    oldest_running: int | None = None
    for item in items:
        started = _int(item.get("startedAt"))
        if is_in_flight(item):
            abandoned = now_ms is not None and started and now_ms - started > ABANDONED_MS
            if started and not abandoned and (oldest_running is None or started < oldest_running):
                oldest_running = started
            continue
        newest = max(newest, started)
        event = event_from_item(item, account_id)
        if event is not None:
            events.append(event)
    if oldest_running is not None:
        newest = min(newest, oldest_running - 1) if newest else 0
    return events, newest or None


async def fetch_items(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    workspace_id: str | None,
    *,
    since_ms: int,
    user_id: str,
    report: CycleReport,
    until_ms: int | None = None,
) -> list[dict[str, Any]]:
    """Every request since ``since_ms`` (and before ``until_ms``), newest first, up to the page
    cap. Raises on a failed page."""
    items: list[dict[str, Any]] = []
    cursor: str | None = None
    request_headers = {**headers, **({"x-org-id": workspace_id} if workspace_id else {})}
    for _ in range(MAX_PAGES):
        params = {
            "since": str(since_ms),
            "category": "inference",
            "limit": str(PAGE_SIZE),
            "userID": user_id,
        }
        if until_ms is not None:
            params["until"] = str(until_ms)
        if cursor:
            params["cursor"] = cursor
        response = await client.get(
            f"{_BASE_URL}/request-logs", params=params, headers=request_headers, timeout=20.0
        )
        response.raise_for_status()
        body = response.json()
        page = body.get("items") if isinstance(body, dict) else None
        if not isinstance(page, list):
            raise ValueError("request-logs answered without an items list")
        report.pages += 1
        items.extend(item for item in page if isinstance(item, dict))
        cursor = body.get("nextCursor")
        if not cursor or not page:
            return items
    report.capped = True
    return items


async def _member_id(
    client: httpx.AsyncClient, headers: dict[str, str], workspace_id: str | None
) -> str:
    """The logged-in member, so a team workspace yields only that member's requests.

    Without it the log would hold every member's requests and they would be credited to this
    account, so a missing answer stops the cycle instead of reading unfiltered.
    """
    response = await client.get(
        f"{_BASE_URL}/orgs/current",
        headers={**headers, **({"x-org-id": workspace_id} if workspace_id else {})},
        timeout=15.0,
    )
    response.raise_for_status()
    body = response.json()
    user_id = body.get("userId") if isinstance(body, dict) else None
    if not isinstance(user_id, str) or not user_id:
        raise LookupError("member_unknown")
    return user_id


def _covered_since(
    state: OpenCodeConsoleState,
    items: list[dict[str, Any]],
    since_ms: int,
    capped: bool,
) -> int:
    """Start of the window the console log has fully covered since the last restart."""
    oldest_read = min((_int(i.get("startedAt")) for i in items), default=since_ms)
    if not state.covered_since_ms:
        return oldest_read if capped else since_ms
    # A cycle that hit the page cap left its older requests unread: the window starts after them.
    return max(state.covered_since_ms, oldest_read) if capped else state.covered_since_ms


def _commit(
    account_id: str,
    events: list[UsageEventPush],
    update: dict[str, Any],
    replace: tuple[int, int, coverage_mod.Holes] | None = None,
) -> int:
    """Ingest the events, then move the state (events first: a crash in between replays safely).

    ``replace`` is a backfill's window ``(from_ms, to_ms, holes)``: the account's sidecar Go-tier rows
    in it, bar the holes, are deleted in the state's transaction, after the console's copy is stored, so a failure
    before this point leaves everything as it was.
    """
    from app.services.maintenance.opencode_console_overlap import replace_sidecar_window
    from app.services.maintenance.rollups import rebuild_rollups_for_pairs
    from app.services.maintenance.windows import rebuild_windows_for_providers
    from app.services.source_controls_rev import reserve_source_writes

    with Session(engine) as session:
        # The ingest reads, then inserts; take SQLite's writer first so contention waits on
        # busy_timeout instead of failing at once ("database is locked").
        reserve_source_writes(session)
        inserted = 0
        if events:
            inserted = (
                EventIngestor(session).ingest(events, sidecar_id=CONSOLE_SIDECAR_ID).events_inserted
            )
        # ingest() commits, which ends the reservation; take the writer again for the state write.
        reserve_source_writes(session)
        row = session.get(OpenCodeConsoleState, account_id) or OpenCodeConsoleState(
            account_id=account_id
        )
        for key, value in update.items():
            setattr(row, key, value)
        session.add(row)
        session.flush()
        touched: set[tuple[str, str]] = set()
        if replace and replace[0] < replace[1]:
            _deleted, touched = replace_sidecar_window(
                session, account_id, replace[0], replace[1], replace[2]
            )
        if row.last_outcome in ("ok", "truncated"):
            # Held sidecar copies of requests the console now supplies would otherwise be listed
            # as unassigned usage, and assigning one would count the request twice.
            coverage_mod.retire_superseded_pending(session, coverage_mod.console_coverage(session))
        session.commit()
        if touched:
            rebuild_rollups_for_pairs(session, touched)
            session.commit()
            rebuild_windows_for_providers(session, sorted({p for p, _a in touched}))
    return inserted


def _has_stored_sidecar_events(account_id: str, since_ms: int) -> bool:
    """Whether the account already holds sidecar-reported Go-tier events in the window."""
    cutoff = datetime.fromtimestamp(since_ms / 1000, tz=UTC)
    with Session(engine) as session:
        return (
            session.exec(
                select(UsageEvent.id)
                .where(
                    UsageEvent.provider_id == PROVIDER_ID,
                    UsageEvent.account_id == canonical_account_id(account_id),
                    UsageEvent.sidecar_id != CONSOLE_SIDECAR_ID,
                    or_(
                        col(UsageEvent.raw_provider_id).is_(None),
                        col(UsageEvent.raw_provider_id) == "opencode-go",
                    ),
                    UsageEvent.ts >= cutoff,
                )
                .limit(1)
            ).first()
            is not None
        )


def _retained_holes(state: OpenCodeConsoleState, now_ms: int) -> coverage_mod.Holes:
    """The holes still inside the log's retention; an open one is kept however old."""
    floor = now_ms - RETENTION_MS
    return tuple(h for h in coverage_mod.holes_of(state) if not h[1] or h[1] > floor)


async def _window_start(
    state: OpenCodeConsoleState, account_id: str, now_ms: int
) -> tuple[int, bool, coverage_mod.Holes]:
    """Where this cycle starts reading, whether it starts a new window, and the window's holes.

    The console owns a request only from the period it covers; before that the sidecar's copy is
    already stored under another id and reading the request again would count it twice. So:

    - the first cycle of an account that already holds sidecar events reads from now on;
    - the first cycle after a failure or a long pause keeps the window and reads from the last
      mark, except for a *hole*: from the instant the sidecar stopped dropping this account's
      events (the failure, or the end of the freshness window after a pause) until now. Those
      requests stay with the sidecar;
    - an account with no stored sidecar events (its Hermes events are held, not stored) is read
      back over the full retention.
    """
    holes = _retained_holes(state, now_ms)
    healthy = state.last_outcome in coverage_mod.GOOD_OUTCOMES
    paused = time.time() - state.last_cycle_at > coverage_mod.FRESH_SECONDS
    if state.covered_since_ms and (not healthy or paused):
        lapse = int(state.last_cycle_at * 1000) + (
            coverage_mod.FRESH_SECONDS * 1000 if healthy else 0
        )
        # A hole that never recovered keeps its start.
        start = next((s for s, end in holes if not end), lapse)
        closed = tuple(h for h in holes if h[1])
        resume = max(now_ms - RETENTION_MS, state.high_water_ms - OVERLAP_MS)
        return resume, True, (*closed, (start, now_ms))
    if not state.covered_since_ms:
        # Nothing read yet (or every try failed): the console has covered nothing.
        if await asyncio.to_thread(_has_stored_sidecar_events, account_id, now_ms - RETENTION_MS):
            return now_ms, True, ()
        return now_ms - RETENTION_MS, False, ()
    if state.high_water_ms:
        return max(now_ms - RETENTION_MS, state.high_water_ms - OVERLAP_MS), False, holes
    return now_ms - RETENTION_MS, False, holes


def _load_state(account_id: str) -> OpenCodeConsoleState:
    with Session(engine) as session:
        row = session.get(OpenCodeConsoleState, account_id)
        return row.model_copy() if row else OpenCodeConsoleState(account_id=account_id)


def _record_failure(account_id: str, outcome: str, state: OpenCodeConsoleState) -> None:
    update: dict[str, Any] = {
        "cycles": state.cycles + 1,
        "last_cycle_at": time.time(),
        "last_outcome": outcome,
        "last_events": 0,
        "consecutive_failures": state.consecutive_failures + 1,
    }
    if state.last_outcome in coverage_mod.GOOD_OUTCOMES:
        # The sidecar stops being superseded from here: its events are kept until the console
        # reads again, and the console skips that stretch.
        now_ms = int(time.time() * 1000)
        update["holes_json"] = json.dumps([*_retained_holes(state, now_ms), (now_ms, 0)])
    _commit(account_id, [], update)


async def _authenticate(
    client: httpx.AsyncClient, collector: Any
) -> tuple[dict[str, str] | None, str | None, str]:
    """Headers, workspace id and member id for the first credential the console accepts.

    The account's ``oc_sk_`` key is tried first: it names its own workspace, so no workspace id is
    sent. A key the console refuses (401/403, for instance one created at account level rather
    than in the workspace) falls through to the console cookies. ``(None, None, "")`` when the
    account holds neither.
    """
    key, _source = await collector.resolve_api_key()
    if key:
        auth = key if key.lower().startswith("bearer ") else f"Bearer {key}"
        headers = {"Authorization": auth, "Accept": "application/json"}
        try:
            return headers, None, await _member_id(client, headers, None)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code not in (401, 403):
                raise
            logger.info(
                "OpenCode console events: key refused (an account-level key cannot read the log), "
                "trying cookies"
            )
    cookie_headers, _ = await collector.console_session_headers()
    if cookie_headers is None:
        return None, None, ""
    workspace_id = await collector.console_workspace_id(client, cookie_headers)
    return cookie_headers, workspace_id, await _member_id(client, cookie_headers, workspace_id)


async def _backfill(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    workspace_id: str | None,
    user_id: str,
    account_id: str,
    report: CycleReport,
) -> None:
    """One step of a scheduled backfill (Data Health ``opencode_console_overlap``): read the
    requests *older than* the covered window, down to ``backfill_from_ms``.

    A step the page cap cuts short lowers coverage to the oldest request it read and keeps the
    flag, so the next cycle continues from there. Run after a good normal cycle; a failure here
    leaves coverage and the flag as they were, and is not an account failure.
    """
    try:
        state = await asyncio.to_thread(_load_state, account_id)
        if not state.backfill_from_ms or not state.covered_since_ms:
            return
        now_ms = int(time.time() * 1000)
        since_ms = max(state.backfill_from_ms, now_ms - RETENTION_MS)
        if since_ms >= state.covered_since_ms:
            await asyncio.to_thread(_commit, account_id, [], {"backfill_from_ms": 0})
            return
        step = CycleReport()
        items = await fetch_items(
            client,
            headers,
            workspace_id,
            since_ms=since_ms,
            # Inclusive of the boundary millisecond; a request read twice dedups on its id.
            until_ms=state.covered_since_ms + 1,
            user_id=user_id,
            report=step,
        )
        lowered = since_ms
        if step.capped:
            lowered = min((_int(i.get("startedAt")) for i in items), default=state.covered_since_ms)
        if lowered >= state.covered_since_ms:
            logger.warning("OpenCode console events: the backfill read did not reach back")
            return
        holes = coverage_mod.holes_of(state)
        items = [i for i in items if not coverage_mod.in_holes(_int(i.get("startedAt")), holes)]
        events, _ = events_from_items(items, account_id, now_ms=now_ms)
        report.inserted += await asyncio.to_thread(
            _commit,
            account_id,
            events,
            {
                "covered_since_ms": lowered,
                "backfill_from_ms": state.backfill_from_ms if step.capped else 0,
            },
            (lowered, state.covered_since_ms, holes),
        )
    except Exception as exc:
        logger.warning("OpenCode console events: backfill step failed: %s", type(exc).__name__)


async def collect_account(client: httpx.AsyncClient, collector: Any) -> CycleReport:
    """Read one account's new requests. Failures are recorded, never raised."""
    account_id = canonical_account_id(collector.account_id or "default")
    report = CycleReport()
    try:
        state = await asyncio.to_thread(_load_state, account_id)
    except Exception as exc:
        logger.warning("OpenCode console events: state unreadable: %s", type(exc).__name__)
        report.outcome = "state_unavailable"
        return report
    try:
        headers, workspace_id, user_id = await _authenticate(client, collector)
        if headers is None:
            report.outcome = "no_credentials"
            if state.last_outcome in coverage_mod.GOOD_OUTCOMES:
                # Coverage must lapse now, not after its freshness window: nothing reads the
                # console for this account any more.
                await asyncio.to_thread(_record_failure, account_id, report.outcome, state)
            return report
        now_ms = int(time.time() * 1000)
        since_ms, restart, holes = await _window_start(state, account_id, now_ms)
        items = await fetch_items(
            client, headers, workspace_id, since_ms=since_ms, user_id=user_id, report=report
        )
        # Requests inside a hole stay with the sidecar, which stored them meanwhile.
        items = [i for i in items if not coverage_mod.in_holes(_int(i.get("startedAt")), holes)]
        events, high_water = events_from_items(items, account_id, now_ms=now_ms)
        report.events = len(events)
        report.outcome = "truncated" if report.capped else "ok"
        covered_since = _covered_since(state, items, since_ms, report.capped)
        # A first read the page cap cut short leaves older requests unread: fetch them in later
        # steps, the same way a scheduled backfill does.
        extra = (
            {"backfill_from_ms": since_ms} if report.capped and not state.covered_since_ms else {}
        )
        report.inserted = await asyncio.to_thread(
            _commit,
            account_id,
            events,
            {
                # With nothing finished the mark still moves to where this cycle started reading.
                "high_water_ms": max(high_water or since_ms, state.high_water_ms),
                "covered_since_ms": covered_since,
                "holes_json": json.dumps(holes),
                "cycles": state.cycles + 1,
                "last_cycle_at": time.time(),
                "last_outcome": report.outcome,
                "last_events": len(events),
                "consecutive_failures": 0,
                **extra,
            },
        )
        await _backfill(client, headers, workspace_id, user_id, account_id, report)
    except LookupError as exc:
        report.outcome = str(exc)
        await asyncio.to_thread(_record_failure, account_id, report.outcome, state)
    except httpx.HTTPStatusError as exc:
        report.outcome = (
            "session_invalid" if exc.response.status_code in (401, 403) else "api_error"
        )
        await asyncio.to_thread(_record_failure, account_id, report.outcome, state)
        logger.warning(
            "OpenCode console events: %s (status=%s)", report.outcome, exc.response.status_code
        )
    except (httpx.HTTPError, ValueError) as exc:
        report.outcome = "api_unavailable"
        await asyncio.to_thread(_record_failure, account_id, report.outcome, state)
        logger.warning("OpenCode console events failed: %s", scrub_log(str(exc)))
    except Exception as exc:
        # Anything else (a locked database, a bug) must still end coverage: a state stuck at
        # "ok" would keep dropping sidecar events that nothing replaces.
        report.outcome = "error"
        logger.warning("OpenCode console events error: %s", type(exc).__name__)
        try:
            await asyncio.to_thread(_record_failure, account_id, report.outcome, state)
        except Exception:
            logger.warning("OpenCode console events: failure could not be recorded")
    return report


def opencode_collectors() -> list[Any]:
    """The live per-account OpenCode collectors, identity-verification runs excluded."""
    from app.services.collector_failover import is_verifier_key
    from app.services.collector_manager import manager

    return [
        smart.collector
        for key, smart in list(manager.smart_collectors.items())
        if key.startswith("opencode:") and not is_verifier_key(key)
    ]


async def collect_all(client: httpx.AsyncClient) -> dict[str, CycleReport]:
    reports: dict[str, CycleReport] = {}
    for collector in opencode_collectors():
        key = collector.account_id or "default"
        try:
            reports[key] = await collect_account(client, collector)
        except Exception as exc:  # one account's failure must not skip the others
            logger.warning("OpenCode console events failed for one account: %s", type(exc).__name__)
            reports[key] = CycleReport(outcome="error")
    return reports


class OpenCodeConsoleEvents:
    """Background task that runs :func:`collect_all` on an interval."""

    def __init__(self, interval_seconds: int):
        self._interval = max(60, interval_seconds)
        self._task: asyncio.Task | None = None
        self._running = False

    def start(self) -> None:
        if self._task is not None:
            return
        self._running = True
        self._task = asyncio.create_task(self._run_loop())
        logger.info("OpenCode console events started: interval=%ss", self._interval)

    async def stop(self) -> None:
        self._running = False
        if self._task is None:
            return
        self._task.cancel()
        try:
            await self._task
        except asyncio.CancelledError:
            logger.debug("OpenCode console events cancelled during shutdown")
        self._task = None

    async def _run_loop(self) -> None:
        # Collectors appear once the first sync has run; let it finish before the first sweep.
        await asyncio.sleep(min(self._interval, 90))
        while self._running:
            try:
                async with httpx.AsyncClient(
                    timeout=20, follow_redirects=False, trust_env=False
                ) as client:
                    await collect_all(client)
            except Exception as exc:
                logger.warning("OpenCode console events error: %s", type(exc).__name__)
            try:
                await asyncio.sleep(self._interval)
            except asyncio.CancelledError:
                return
