"""Usage events from the Cursor dashboard's billing items for unified Grok logins.

Grok Build and Grok Bot report per-request token usage on grok.com/dashboard/usage, which is backed by
Cursor's dashboard billing-items API. A unified Grok login (Cursor-issued JWT, stored by the sidecar
from ~/.grok/auth.json as `xai_access`) can read its own account's items at cursor.com:

    GET https://cursor.com/api/dashboard/v2/query-billing-items
        ?scope=user&startTime=<ISO>&endTime=<ISO>&pageSize=100[&cursor=<nextCursor>]
    Cookie: WorkosCursorSessionToken=<JWT sub>::<key>

The endpoint accepts a window of at most 31 days, answers newest first with
`{data, pagination: {hasMore, nextCursor}, usageTypeVisible}`, and keeps about 90 days. Each
billing item with token meters becomes one usage event whose id derives from `billingItemId`, so
reading it twice is harmless (the ingest dedup absorbs it).

The collector is a server-side background loop. It reads only accounts with a Cursor-issued login,
verifies the token's email with `GetMe`, and attributes the items to that account. While an account
reads cleanly, the local sidecar's unified-login `xai_cli` events inside the covered window are
superseded (see `xai_cloud_coverage`). A failed cycle opens a hole; on recovery the collector skips
that stretch so the sidecar's copies stay.
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx
from sqlmodel import Session, col, select

from app.core.date_utils import parse_iso8601_utc
from app.core.db import engine
from app.core.source_apps import GROK_BOT, GROK_BUILD, XAI_CLI, XAI_CLOUD
from app.core.utils import http_request_with_retry, scrub_log
from app.models.db import UsageEvent, XaiCloudState
from app.models.schemas import UsageEventPush
from app.services import xai_cloud_coverage as coverage_mod
from app.services.account_identity import EMAIL_RE, canonical_account_id
from app.services.collectors import xai_cursor
from app.services.event_ingestor import EventIngestor
from app.services.token_cache import token_cache

logger = logging.getLogger(__name__)

PROVIDER_ID = "xai"
ACCOUNT_SOURCE = "cloud"
CLOUD_SIDECAR_ID = coverage_mod.CLOUD_SIDECAR_ID
EVENT_ID_PREFIX = coverage_mod.EVENT_ID_PREFIX

_BILLING_URL = "https://cursor.com/api/dashboard/v2/query-billing-items"
PAGE_SIZE = 100
MAX_PAGES = 100
# The dashboard keeps about 90 days of billing items; a window may span at most 31 days.
RETENTION_MS = 90 * 24 * 3600 * 1000
MAX_WINDOW_MS = 30 * 24 * 3600 * 1000
# A request that appeared just before the last read is read again.
OVERLAP_MS = 10 * 60 * 1000
_EFFORTS = frozenset({"low", "medium", "high", "xhigh", "max"})
_PRODUCT_SOURCE_APPS = {"cursor": GROK_BUILD, "grok-bot": GROK_BOT}
_TOKEN_FIELDS = (
    ("prompt-text-tokens", "tokens_input"),
    ("completion-text-tokens", "tokens_output"),
    ("cached-prompt-text-tokens", "tokens_cache_read"),
    ("cache-write-text-tokens", "tokens_cache_create"),
)


@dataclass
class CycleReport:
    outcome: str = "never_run"
    events: int = 0
    inserted: int = 0
    pages: int = 0
    capped: bool = False


@dataclass
class WindowRead:
    items: list[dict[str, Any]]
    # Earliest epoch ms such that [floor_ms, end_ms) has been read completely.
    floor_ms: int


def _int(value: Any) -> int:
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def _iso_ms(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, tz=UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _event_time(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return parse_iso8601_utc(value).astimezone(UTC)
    except (TypeError, ValueError):
        return None


def _parse_ms(value: Any) -> int | None:
    parsed = _event_time(value)
    return int(parsed.timestamp() * 1000) if parsed is not None else None


def source_app_for(product: Any) -> str:
    product_name = str(product or "").strip().lower()
    return _PRODUCT_SOURCE_APPS.get(product_name, XAI_CLOUD)


def normalize_model(raw_model: Any) -> tuple[str, str | None]:
    """The seeded model id and effort from a dashboard model slug.

    The dashboard folds effort and the Fast variant into the model string
    (`grok-4.7-xhigh-fast`, `claude-sonnet-5-5-high`); pricing rows are per model, so strip
    the effort segment into `effort` while keeping a Fast suffix as its own model row.
    """
    name = str(raw_model or "").strip().lower() or "unknown"
    base = name
    fast = False
    if base.endswith("-fast"):
        fast = True
        base = base[:-5]
    effort: str | None = None
    parts = base.rsplit("-", 1)
    if len(parts) == 2 and parts[1] in _EFFORTS:
        effort = parts[1]
        base = parts[0]
    model = f"{base}-fast" if fast and base else base
    return model or name, effort


def _contracted_usd(item: dict[str, Any]) -> float | None:
    pricing = item.get("pricing")
    if not isinstance(pricing, dict):
        return None
    currency = pricing.get("currency")
    if currency is not None and str(currency).upper() != "USD":
        return None
    raw = pricing.get("contracted")
    if raw is None:
        return None
    try:
        amount = float(raw)
    except (TypeError, ValueError):
        return None
    if amount <= 0 or not math.isfinite(amount):
        return None
    return amount


def event_from_item(item: dict[str, Any], account_id: str) -> UsageEventPush | None:
    """One billing item with token meters as a usage event, or None when it carries none."""
    if not isinstance(item, dict):
        return None
    item_id = item.get("billingItemId")
    stamp = _event_time(item.get("eventTime"))
    usage = item.get("usage")
    if not isinstance(item_id, str) or not item_id or stamp is None or not isinstance(usage, dict):
        return None
    counts = {field: _int(usage.get(key)) for key, field in _TOKEN_FIELDS}
    if not any(counts.values()):
        return None
    display = item.get("displayExtras")
    raw_model = display.get("model") if isinstance(display, dict) else None
    model_id, effort = normalize_model(raw_model if isinstance(raw_model, str) else "unknown")
    return UsageEventPush(
        provider_id=PROVIDER_ID,
        source_app=source_app_for(item.get("product")),
        account_id=canonical_account_id(account_id),
        account_source=ACCOUNT_SOURCE,
        event_id=f"{EVENT_ID_PREFIX}{item_id}",
        ts=stamp.isoformat(),
        model_id=model_id,
        effort=effort,
        tokens_input=counts["tokens_input"],
        tokens_output=counts["tokens_output"],
        tokens_cache_read=counts["tokens_cache_read"],
        tokens_cache_create=counts["tokens_cache_create"],
        cost_usd=_contracted_usd(item),
        kind="message",
    )


def events_from_items(items: list[dict[str, Any]], account_id: str) -> list[UsageEventPush]:
    events: list[UsageEventPush] = []
    for item in items:
        event = event_from_item(item, account_id)
        if event is not None:
            events.append(event)
    return events


def request_headers(access: str) -> dict[str, str]:
    cookie = xai_cursor.session_cookie_header(access)
    if cookie is None:
        raise ValueError("not a Cursor login")
    return {
        "Cookie": cookie,
        "Origin": "https://cursor.com",
        "Referer": "https://cursor.com/dashboard/usage",
        "Accept": "application/json",
        "User-Agent": "runway-ai-usage-tracker/1.0",
    }


def _chunks(start_ms: int, end_ms: int) -> list[tuple[int, int]]:
    """The window split into at most 30-day chunks, newest first."""
    chunks: list[tuple[int, int]] = []
    cursor = end_ms
    while cursor > start_ms:
        chunk_start = max(start_ms, cursor - MAX_WINDOW_MS)
        chunks.append((chunk_start, cursor))
        cursor = chunk_start
    return chunks


async def fetch_items(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    *,
    start_ms: int,
    end_ms: int,
    report: CycleReport,
) -> WindowRead:
    """Every billing item in [start_ms, end_ms), newest chunks first, up to the page cap.

    Raises on a failed page or a malformed body. `floor_ms` is the oldest instant the read
    covers continuously through `end_ms`; when the page cap cuts a chunk short it is the oldest
    item read in that chunk (or the chunk's start if no page of it was read).
    """
    items: list[dict[str, Any]] = []
    covered_floor = end_ms
    if start_ms >= end_ms:
        return WindowRead(items=items, floor_ms=covered_floor)
    for chunk_start, chunk_end in _chunks(start_ms, end_ms):
        if report.pages >= MAX_PAGES:
            report.capped = True
            break
        chunk_items: list[dict[str, Any]] = []
        cursor: str | None = None
        done = False
        while True:
            if report.pages >= MAX_PAGES:
                report.capped = True
                break
            params: dict[str, str] = {
                "scope": "user",
                "startTime": _iso_ms(chunk_start),
                "endTime": _iso_ms(chunk_end),
                "pageSize": str(PAGE_SIZE),
            }
            if cursor:
                params["cursor"] = cursor
            response = await http_request_with_retry(
                client,
                "GET",
                _BILLING_URL,
                params=params,
                headers=headers,
                timeout=20.0,
                follow_redirects=False,
            )
            report.pages += 1
            response.raise_for_status()
            try:
                body = response.json()
            except ValueError:
                raise ValueError("billing-items answered without JSON") from None
            if not isinstance(body, dict) or not isinstance(body.get("data"), list):
                raise ValueError("billing-items answered without a data list")
            page = [item for item in body["data"] if isinstance(item, dict)]
            chunk_items.extend(page)
            pagination = body.get("pagination")
            pagination = pagination if isinstance(pagination, dict) else {}
            has_more = bool(pagination.get("hasMore"))
            next_cursor = pagination.get("nextCursor")
            if not has_more:
                done = True
                break
            if not isinstance(next_cursor, str) or not next_cursor:
                raise ValueError("billing-items pagination has no next cursor")
            if not page:
                raise ValueError("billing-items page is empty while hasMore")
            cursor = next_cursor
        items.extend(chunk_items)
        if done:
            covered_floor = chunk_start
            continue
        times = [ms for item in chunk_items if (ms := _parse_ms(item.get("eventTime"))) is not None]
        # The page ended at this oldest item; older pages may hold items at the same millisecond,
        # so the fully read range starts just after it (a backfill picks those up).
        covered_floor = min(min(times) + 1, chunk_end) if times else chunk_end
        break
    return WindowRead(items=items, floor_ms=covered_floor)


def _merge_holes(*groups: coverage_mod.Holes) -> coverage_mod.Holes:
    holes = sorted((h for group in groups for h in group), key=lambda h: h[0])
    merged: list[list[int]] = []
    for start, end in holes:
        if merged and (merged[-1][1] == 0 or start <= merged[-1][1]):
            if merged[-1][1] != 0:
                merged[-1][1] = 0 if end == 0 else max(merged[-1][1], end)
            continue
        merged.append([start, end])
    return tuple((int(start), int(end)) for start, end in merged)


def pending_gaps_of(state: XaiCloudState) -> coverage_mod.Holes:
    """Cloud-owned stretches inside the covered window still unread after a page cap."""
    if not state.pending_gaps_json:
        return ()
    try:
        raw = json.loads(state.pending_gaps_json)
    except (TypeError, ValueError):
        return ()
    if not isinstance(raw, list):
        return ()
    gaps: list[tuple[int, int]] = []
    for item in raw:
        if not isinstance(item, list) or len(item) != 2:
            continue
        try:
            start, end = int(item[0]), int(item[1])
        except (TypeError, ValueError):
            continue
        if end > start:
            gaps.append((start, end))
    return _merge_holes(tuple(gaps))


def _gaps_json(gaps: coverage_mod.Holes) -> str:
    return json.dumps([list(gap) for gap in gaps])


def _load_state(account_id: str) -> XaiCloudState:
    with Session(engine) as session:
        row = session.get(XaiCloudState, account_id)
        return row.model_copy() if row else XaiCloudState(account_id=account_id)


def _load_all_states() -> dict[str, XaiCloudState]:
    with Session(engine) as session:
        return {row.account_id: row.model_copy() for row in session.exec(select(XaiCloudState))}


def _has_stored_sidecar_events(account_id: str, since_ms: int) -> bool:
    """Whether the account already holds sidecar events from the unified login in the window."""
    cutoff = datetime.fromtimestamp(since_ms / 1000, tz=UTC)
    with Session(engine) as session:
        return (
            session.exec(
                select(UsageEvent.id)
                .where(
                    UsageEvent.provider_id == PROVIDER_ID,
                    UsageEvent.account_id == canonical_account_id(account_id),
                    UsageEvent.sidecar_id != CLOUD_SIDECAR_ID,
                    UsageEvent.source_app == XAI_CLI,
                    col(UsageEvent.credential_origin).like("file:%"),
                    UsageEvent.ts >= cutoff,
                )
                .limit(1)
            ).first()
            is not None
        )


def _retained_holes(state: XaiCloudState, now_ms: int) -> coverage_mod.Holes:
    floor = now_ms - RETENTION_MS
    return tuple(h for h in coverage_mod.holes_of(state) if not h[1] or h[1] > floor)


async def _window_start(
    state: XaiCloudState, account_id: str, now_ms: int
) -> tuple[int, bool, coverage_mod.Holes]:
    """Where this cycle starts reading, whether it starts a new window, and the window's holes."""
    holes = _retained_holes(state, now_ms)
    healthy = state.last_outcome in coverage_mod.GOOD_OUTCOMES
    paused = time.time() - state.last_cycle_at > coverage_mod.FRESH_SECONDS
    if state.covered_since_ms and (not healthy or paused):
        lapse = int(state.last_cycle_at * 1000) + (
            coverage_mod.FRESH_SECONDS * 1000 if healthy else 0
        )
        start = next((s for s, end in holes if not end), lapse)
        closed = tuple(h for h in holes if h[1])
        resume = now_ms - RETENTION_MS
        if state.high_water_ms:
            resume = max(resume, state.high_water_ms - OVERLAP_MS)
        resume = max(resume, state.covered_since_ms)
        return resume, True, _merge_holes(closed, ((start, now_ms),))
    if not state.covered_since_ms:
        if await asyncio.to_thread(_has_stored_sidecar_events, account_id, now_ms - RETENTION_MS):
            return now_ms, True, ()
        return now_ms - RETENTION_MS, False, ()
    if state.high_water_ms:
        start = max(now_ms - RETENTION_MS, state.high_water_ms - OVERLAP_MS)
    else:
        start = now_ms - RETENTION_MS
    start = max(start, state.covered_since_ms)
    return min(start, now_ms), False, holes


def _commit(
    account_id: str,
    events: list[UsageEventPush],
    update: dict[str, Any],
    replace: tuple[int, int, coverage_mod.Holes] | None = None,
) -> int:
    """Ingest the events, then move the state (events first: a crash in between replays safely)."""
    from app.services.maintenance.rollups import rebuild_rollups_for_pairs
    from app.services.maintenance.windows import rebuild_windows_for_providers
    from app.services.maintenance.xai_cloud_overlap import replace_sidecar_window
    from app.services.source_controls_rev import reserve_source_writes

    with Session(engine) as session:
        reserve_source_writes(session)
        inserted = 0
        if events:
            inserted = (
                EventIngestor(session).ingest(events, sidecar_id=CLOUD_SIDECAR_ID).events_inserted
            )
        reserve_source_writes(session)
        row = session.get(XaiCloudState, account_id) or XaiCloudState(account_id=account_id)
        for key, value in update.items():
            setattr(row, key, value)
        session.add(row)
        session.flush()
        touched: set[tuple[str, str]] = set()
        if replace and replace[0] < replace[1]:
            _deleted, touched = replace_sidecar_window(
                session, account_id, replace[0], replace[1], replace[2]
            )
        if row.last_outcome in coverage_mod.GOOD_OUTCOMES:
            # Held sidecar copies of requests the cloud ledger now supplies would otherwise be
            # listed as unassigned usage; assigning one is dropped as a duplicate at ingest.
            coverage_mod.retire_superseded_pending(session, coverage_mod.cloud_coverage(session))
        session.commit()
        if touched:
            rebuild_rollups_for_pairs(session, touched)
            session.commit()
            rebuild_windows_for_providers(session, sorted({p for p, _a in touched}))
    return inserted


def _record_failure(account_id: str, outcome: str, state: XaiCloudState) -> None:
    update: dict[str, Any] = {
        "cycles": state.cycles + 1,
        "last_cycle_at": time.time(),
        "last_outcome": outcome,
        "last_events": 0,
        "consecutive_failures": state.consecutive_failures + 1,
    }
    if state.last_outcome in coverage_mod.GOOD_OUTCOMES:
        now_ms = int(time.time() * 1000)
        # A paused account's coverage lapsed a freshness window after its last good cycle, so the
        # sidecar kept events from that lapse on: the hole starts there, not at this failure.
        hole_start = now_ms
        if state.last_cycle_at:
            hole_start = min(
                now_ms,
                int(state.last_cycle_at * 1000) + coverage_mod.FRESH_SECONDS * 1000,
            )
        holes = _merge_holes(_retained_holes(state, now_ms), ((hole_start, 0),))
        update["holes_json"] = json.dumps([list(h) for h in holes])
    _commit(account_id, [], update)


async def _verify_account(client: httpx.AsyncClient, account_id: str, access: str) -> str | None:
    """None when the token is a Cursor login for this account, else a failure outcome."""
    if not xai_cursor.is_cursor_token(access):
        return "no_credentials"
    try:
        response = await xai_cursor.post(client, xai_cursor.ME_URL, access)
    except httpx.HTTPError:
        raise
    if response.status_code in (401, 403):
        await token_cache.observe_response(response)
        return "session_invalid"
    if response.status_code != 200:
        return "api_error"
    try:
        body = response.json()
    except ValueError:
        return "identity_unknown"
    email = body.get("email") if isinstance(body, dict) else None
    if not isinstance(email, str) or not EMAIL_RE.match(email.strip()):
        return "identity_unknown"
    if canonical_account_id(email.strip()) != canonical_account_id(account_id):
        return "account_mismatch"
    return None


async def _backfill(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    account_id: str,
    report: CycleReport,
) -> None:
    """One capped step of a scheduled backfill below the covered window."""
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
        read = await fetch_items(
            client,
            headers,
            start_ms=since_ms,
            end_ms=state.covered_since_ms,
            report=step,
        )
        lowered = since_ms
        if step.capped:
            lowered = max(since_ms, min(read.floor_ms, state.covered_since_ms))
        if lowered >= state.covered_since_ms:
            logger.warning("Grok cloud events: the backfill read did not reach back")
            return
        holes = coverage_mod.holes_of(state)
        items = [
            item
            for item in read.items
            if (ms := _parse_ms(item.get("eventTime"))) is None
            or not coverage_mod.in_holes(ms, holes)
        ]
        events = events_from_items(items, account_id)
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
        logger.warning("Grok cloud events: backfill step failed: %s", type(exc).__name__)


async def _backfill_pending(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    account_id: str,
    report: CycleReport,
) -> None:
    """One capped step reading a cloud-owned unread stretch left by a page-capped cycle.

    The sidecar's copies of these requests were already superseded at ingest, so the cloud must
    supply them: the read stretch's cloud copy replaces any sidecar rows still present in it.
    """
    try:
        state = await asyncio.to_thread(_load_state, account_id)
        gaps = pending_gaps_of(state)
        if not gaps:
            return
        now_ms = int(time.time() * 1000)
        start_ms, end_ms = gaps[0]
        start_ms = max(start_ms, now_ms - RETENTION_MS)
        if start_ms >= end_ms:
            remaining = gaps[1:]
            await asyncio.to_thread(
                _commit, account_id, [], {"pending_gaps_json": _gaps_json(remaining)}
            )
            return
        step = CycleReport()
        read = await fetch_items(
            client,
            headers,
            start_ms=start_ms,
            end_ms=end_ms,
            report=step,
        )
        read_from = start_ms if not step.capped else max(start_ms, min(read.floor_ms, end_ms))
        if read_from >= end_ms or (step.capped and read_from <= start_ms):
            logger.warning("Grok cloud events: the pending-gap read did not reach back")
            return
        if step.capped:
            remaining = _merge_holes(gaps[1:], ((start_ms, read_from),))
        else:
            remaining = gaps[1:]
        holes = coverage_mod.holes_of(state)
        items = [
            item
            for item in read.items
            if (ms := _parse_ms(item.get("eventTime"))) is None
            or not coverage_mod.in_holes(ms, holes)
        ]
        events = events_from_items(items, account_id)
        report.inserted += await asyncio.to_thread(
            _commit,
            account_id,
            events,
            {"pending_gaps_json": _gaps_json(remaining)},
            (read_from, end_ms, holes),
        )
    except Exception as exc:
        logger.warning("Grok cloud events: pending-gap backfill failed: %s", type(exc).__name__)


async def collect_account(client: httpx.AsyncClient, account_id: str, access: str) -> CycleReport:
    """Read one account's new billing items. Failures are recorded, never raised."""
    account_id = canonical_account_id(account_id)
    report = CycleReport()
    try:
        state = await asyncio.to_thread(_load_state, account_id)
    except Exception as exc:
        logger.warning("Grok cloud events: state unreadable: %s", type(exc).__name__)
        report.outcome = "state_unavailable"
        return report
    try:
        failure = await _verify_account(client, account_id, access)
        if failure is not None:
            report.outcome = failure
            if failure != "no_credentials" or state.last_outcome in coverage_mod.GOOD_OUTCOMES:
                await asyncio.to_thread(_record_failure, account_id, failure, state)
            return report
        headers = request_headers(access)
        now_ms = int(time.time() * 1000)
        since_ms, restart, holes = await _window_start(state, account_id, now_ms)
        read = await fetch_items(client, headers, start_ms=since_ms, end_ms=now_ms, report=report)
        items = [
            item
            for item in read.items
            if (ms := _parse_ms(item.get("eventTime"))) is None
            or not coverage_mod.in_holes(ms, holes)
        ]
        events = events_from_items(items, account_id)
        report.events = len(events)
        report.outcome = "truncated" if report.capped else "ok"
        pending_gaps = pending_gaps_of(state)
        if state.covered_since_ms:
            covered_since = state.covered_since_ms
            gap_start = max(since_ms, state.high_water_ms) if state.high_water_ms else since_ms
            if report.capped and read.floor_ms > gap_start:
                # The unread stretch was already inside the covered window, so its sidecar copies
                # were superseded at ingest; schedule the cloud read instead of leaving a hole.
                pending_gaps = _merge_holes(pending_gaps, ((gap_start, read.floor_ms),))
        elif restart:
            covered_since = now_ms
        elif report.capped:
            covered_since = max(since_ms, read.floor_ms)
        else:
            covered_since = since_ms
        extra = (
            {"backfill_from_ms": since_ms} if report.capped and not state.covered_since_ms else {}
        )
        report.inserted = await asyncio.to_thread(
            _commit,
            account_id,
            events,
            {
                "high_water_ms": max(now_ms, state.high_water_ms),
                "covered_since_ms": covered_since,
                "holes_json": json.dumps([list(h) for h in holes]),
                "pending_gaps_json": _gaps_json(pending_gaps),
                "cycles": state.cycles + 1,
                "last_cycle_at": time.time(),
                "last_outcome": report.outcome,
                "last_events": len(events),
                "consecutive_failures": 0,
                **extra,
            },
        )
        if state.backfill_from_ms or extra.get("backfill_from_ms"):
            await _backfill(client, headers, account_id, report)
        if pending_gaps:
            await _backfill_pending(client, headers, account_id, report)
    except httpx.HTTPStatusError as exc:
        report.outcome = (
            "session_invalid" if exc.response.status_code in (401, 403) else "api_error"
        )
        await asyncio.to_thread(_record_failure, account_id, report.outcome, state)
        logger.warning(
            "Grok cloud events: %s (status=%s)", report.outcome, exc.response.status_code
        )
    except (httpx.HTTPError, ValueError) as exc:
        report.outcome = "api_unavailable"
        await asyncio.to_thread(_record_failure, account_id, report.outcome, state)
        logger.warning("Grok cloud events failed: %s", scrub_log(str(exc)))
    except Exception as exc:
        report.outcome = "error"
        logger.warning("Grok cloud events error: %s", type(exc).__name__)
        try:
            await asyncio.to_thread(_record_failure, account_id, report.outcome, state)
        except Exception:
            logger.warning("Grok cloud events: failure could not be recorded")
    return report


async def collect_all(client: httpx.AsyncClient) -> dict[str, CycleReport]:
    reports: dict[str, CycleReport] = {}
    candidates = await token_cache.get_account_source_candidates("xai")
    by_account: dict[str, list[str]] = {}
    for candidate in candidates:
        slot = candidate.get("account_slot")
        tokens = candidate.get("tokens")
        if not isinstance(slot, str) or slot == "default" or not isinstance(tokens, dict):
            continue
        access = tokens.get("xai_access")
        if not isinstance(access, str) or not access.strip():
            continue
        access = access.strip()
        if not xai_cursor.is_cursor_token(access):
            continue
        by_account.setdefault(canonical_account_id(slot), []).append(access)
    try:
        states = await asyncio.to_thread(_load_all_states)
    except Exception:
        states = {}
    accounts = list(dict.fromkeys([*sorted(by_account), *sorted(states)]))
    for account in accounts:
        logins = by_account.get(account, [])
        if not logins:
            state = states.get(account)
            if state is not None and state.last_outcome in coverage_mod.GOOD_OUTCOMES:
                await asyncio.to_thread(_record_failure, account, "no_credentials", state)
                reports[account] = CycleReport(outcome="no_credentials")
            continue
        last: CycleReport | None = None
        seen: set[str] = set()
        for access in logins:
            if access in seen:
                continue
            seen.add(access)
            report = await collect_account(client, account, access)
            last = report
            if report.outcome in coverage_mod.GOOD_OUTCOMES:
                break
            if report.outcome in ("api_error", "api_unavailable", "error"):
                break
        if last is not None:
            reports[account] = last
    return reports


class XaiCloudEvents:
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
        logger.info("Grok cloud events started: interval=%ss", self._interval)

    async def stop(self) -> None:
        self._running = False
        if self._task is None:
            return
        self._task.cancel()
        try:
            await self._task
        except asyncio.CancelledError:
            logger.debug("Grok cloud events cancelled during shutdown")
        self._task = None

    async def _run_loop(self) -> None:
        # The token cache fills as sidecars report; let the first sync finish before the first sweep.
        await asyncio.sleep(min(self._interval, 90))
        while self._running:
            try:
                async with httpx.AsyncClient(
                    timeout=20, follow_redirects=False, trust_env=False
                ) as client:
                    await collect_all(client)
            except Exception as exc:
                logger.warning("Grok cloud events error: %s", type(exc).__name__)
            try:
                await asyncio.sleep(self._interval)
            except asyncio.CancelledError:
                return
