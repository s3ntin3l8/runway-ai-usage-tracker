"""Usage events from the OpenCode console's per-request log.

Each OpenCode account's console lists the inference requests made with that account (Hermes,
the OpenCode CLI, any client), so an event read here belongs to that account without inference.
That is what the sidecar cannot offer: neither Hermes nor OpenCode records which pooled key served
a call.

``GET /console/api/request-logs`` takes the console session cookies plus ``x-org-id``; ``since``
(epoch ms), ``category=inference``, ``limit`` (at most 100), an optional ``userID`` and ``cursor``
(the previous page's ``nextCursor``). It answers newest first with ``{items, nextCursor,
retentionDays}``; the log keeps 30 days.

The pure mapping (:func:`event_from_item`) and the paging are separate from the loop so they can be
tested with recorded payloads. Every event id derives from the request id, so reading a request
twice is harmless: the ingest dedup absorbs it.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx
from sqlmodel import Session

from app.core.db import engine
from app.core.source_apps import HERMES, OPENCODE
from app.core.utils import scrub_log
from app.models.db import OpenCodeConsoleState
from app.models.schemas import UsageEventPush
from app.services import opencode_console_coverage as coverage_mod
from app.services.event_ingestor import EventIngestor

logger = logging.getLogger(__name__)

CONSOLE_SIDECAR_ID = coverage_mod.CONSOLE_SIDECAR_ID
ACCOUNT_SOURCE = "console"
PROVIDER_ID = "opencode"
EVENT_ID_PREFIX = "opencode-console|"

_BASE_URL = "https://opencode.ai/console/api"
PAGE_SIZE = 100  # the endpoint answers 400 above this
MAX_PAGES = 300  # 30 000 requests in one cycle; the log keeps 30 days
RETENTION_MS = 30 * 24 * 3600 * 1000
# A request that was still running when an earlier cycle read the log is read again.
OVERLAP_MS = 10 * 60 * 1000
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
    return UsageEventPush(
        **common,
        tokens_input=_int(item.get("inputTokens")),
        tokens_output=_int(item.get("outputTokens")),
        tokens_cache_read=_int(item.get("cacheReadTokens")),
        tokens_cache_create=_int(item.get("cacheWriteTokens")),
        tokens_reasoning=_int(item.get("reasoningTokens")),
        cost_usd=float(cost) if isinstance(cost, int | float) else None,
        effort=effort if effort in _EFFORTS else None,
        latency_ms=_int(duration) if duration is not None else None,
        stop_reason=finish.get("reason") if isinstance(finish, dict) else None,
        kind="message",
    )


def events_from_items(
    items: list[dict[str, Any]], account_id: str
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
            if started and (oldest_running is None or started < oldest_running):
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
    workspace_id: str,
    *,
    since_ms: int,
    user_id: str,
    report: CycleReport,
) -> list[dict[str, Any]]:
    """Every request since ``since_ms``, newest first. Raises on a failed page."""
    items: list[dict[str, Any]] = []
    cursor: str | None = None
    request_headers = {**headers, "x-org-id": workspace_id}
    for _ in range(MAX_PAGES):
        params = {
            "since": str(since_ms),
            "category": "inference",
            "limit": str(PAGE_SIZE),
            "userID": user_id,
        }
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


async def _member_id(client: httpx.AsyncClient, headers: dict[str, str], workspace_id: str) -> str:
    """The logged-in member, so a team workspace yields only that member's requests.

    Without it the log would hold every member's requests and they would be credited to this
    account, so a missing answer stops the cycle instead of reading unfiltered.
    """
    response = await client.get(
        f"{_BASE_URL}/orgs/current", headers={**headers, "x-org-id": workspace_id}, timeout=15.0
    )
    response.raise_for_status()
    body = response.json()
    user_id = body.get("userId") if isinstance(body, dict) else None
    if not isinstance(user_id, str) or not user_id:
        raise LookupError("member_unknown")
    return user_id


def _commit(account_id: str, events: list[UsageEventPush], update: dict[str, Any]) -> int:
    """Ingest the events, then move the state (events first: a crash in between replays safely)."""
    with Session(engine) as session:
        inserted = 0
        if events:
            inserted = (
                EventIngestor(session).ingest(events, sidecar_id=CONSOLE_SIDECAR_ID).events_inserted
            )
        row = session.get(OpenCodeConsoleState, account_id) or OpenCodeConsoleState(
            account_id=account_id
        )
        for key, value in update.items():
            setattr(row, key, value)
        session.add(row)
        session.flush()
        if row.last_outcome in ("ok", "truncated"):
            # Held sidecar copies of requests the console now supplies would otherwise be listed
            # as unassigned usage, and assigning one would count the request twice.
            coverage_mod.retire_superseded_pending(session, coverage_mod.console_coverage(session))
        session.commit()
    return inserted


def _load_state(account_id: str) -> OpenCodeConsoleState:
    with Session(engine) as session:
        row = session.get(OpenCodeConsoleState, account_id)
        return row.model_copy() if row else OpenCodeConsoleState(account_id=account_id)


def _record_failure(account_id: str, outcome: str, state: OpenCodeConsoleState) -> None:
    _commit(
        account_id,
        [],
        {
            "cycles": state.cycles + 1,
            "last_cycle_at": time.time(),
            "last_outcome": outcome,
            "last_events": 0,
            "consecutive_failures": state.consecutive_failures + 1,
        },
    )


async def collect_account(client: httpx.AsyncClient, collector: Any) -> CycleReport:
    """Read one account's new requests. Failures are recorded, never raised."""
    account_id = collector.account_id or "default"
    report = CycleReport()
    state = await asyncio.to_thread(_load_state, account_id)
    try:
        headers, _source = await collector.console_session_headers()
        if headers is None:
            report.outcome = "no_cookies"
            return report
        workspace_id = await collector.console_workspace_id(client, headers)
        user_id = await _member_id(client, headers, workspace_id)
        now_ms = int(time.time() * 1000)
        since_ms = (
            max(now_ms - RETENTION_MS, state.high_water_ms - OVERLAP_MS)
            if state.high_water_ms
            else now_ms - RETENTION_MS
        )
        items = await fetch_items(
            client, headers, workspace_id, since_ms=since_ms, user_id=user_id, report=report
        )
        events, high_water = events_from_items(items, account_id)
        report.events = len(events)
        report.outcome = "truncated" if report.capped else "ok"
        report.inserted = await asyncio.to_thread(
            _commit,
            account_id,
            events,
            {
                "high_water_ms": max(high_water or 0, state.high_water_ms),
                "covered_since_ms": state.covered_since_ms
                or (
                    min((_int(i.get("startedAt")) for i in items), default=since_ms)
                    if report.capped
                    else since_ms
                ),
                "cycles": state.cycles + 1,
                "last_cycle_at": time.time(),
                "last_outcome": report.outcome,
                "last_events": len(events),
                "consecutive_failures": 0,
            },
        )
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
        reports[collector.account_id or "default"] = await collect_account(client, collector)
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
