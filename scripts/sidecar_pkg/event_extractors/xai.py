"""Extract completed Grok CLI turn usage from ``updates.jsonl`` and agent-host ``usage.json`` files."""

from __future__ import annotations

import json
import logging
import math
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import unquote

_REPO_ROOT = Path(__file__).resolve().parents[3]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from app.core.source_apps import XAI_CLI  # noqa: E402
from app.models.schemas import UsageEventPush  # noqa: E402

_MAX_COUNTER = 2**63 - 1

logger = logging.getLogger("runway.sidecar.xai")

_MODEL_ALIASES = {"default": "auto"}


def _normalize_model_id(model: str) -> str:
    normalized = model.strip()
    return _MODEL_ALIASES.get(normalized.lower(), normalized)


def _nonnegative_number(value: Any) -> bool:
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return value >= 0
    return isinstance(value, float) and math.isfinite(value) and value >= 0


def _count(data: dict[str, Any], *keys: str) -> int:
    """Return the first valid, non-negative integer field from ``data``."""
    for key in keys:
        value = data.get(key)
        if _nonnegative_number(value) and value <= _MAX_COUNTER:
            return int(value)
    return 0


def _parse_timestamp(value: Any) -> datetime | None:
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)
        except ValueError:
            return None
    if isinstance(value, int) and not isinstance(value, bool):
        # ACP journals use RFC3339 timestamps; accept epoch milliseconds too.
        try:
            epoch = value / 1000 if value > 10_000_000_000 else value
            return datetime.fromtimestamp(epoch, tz=UTC)
        except (OverflowError, OSError, ValueError):
            return None
    if isinstance(value, float) and math.isfinite(value):
        try:
            epoch = value / 1000 if value > 10_000_000_000 else value
            return datetime.fromtimestamp(epoch, tz=UTC)
        except (OverflowError, OSError, ValueError):
            return None
    return None


def _timestamp(value: Any, fallback: datetime) -> datetime:
    parsed = _parse_timestamp(value)
    return parsed if parsed is not None else fallback


def _usage_row(
    raw: Any,
    *,
    model: str,
    usage_incomplete: bool,
    session_id: str,
    prompt_id: str,
    account_id: str,
    ts: datetime,
    cwd: str | None,
    elapsed_ms: int | None,
) -> UsageEventPush | None:
    if not isinstance(raw, dict):
        return None

    model = _normalize_model_id(model)
    input_full = _count(raw, "inputTokens", "input_tokens")
    headless_input = any(
        key in raw
        for key in (
            "cacheReadInputTokens",
            "cache_read_input_tokens",
            "cacheCreationInputTokens",
            "cache_creation_input_tokens",
        )
    )
    cache_read = _count(
        raw,
        "cachedReadTokens",
        "cached_read_tokens",
        "cacheReadInputTokens",
        "cache_read_input_tokens",
    )
    cache_create = _count(
        raw,
        "cacheCreationTokens",
        "cache_creation_tokens",
        "cacheCreationInputTokens",
        "cache_creation_input_tokens",
    )
    output_full = _count(raw, "outputTokens", "output_tokens")
    if not headless_input:
        cache_read = min(cache_read, input_full)
        cache_create = min(cache_create, input_full - cache_read)
    reasoning = min(_count(raw, "reasoningTokens", "reasoning_tokens"), output_full)
    # Cache and reasoning counters are subsets of input/output. Store disjoint
    # buckets because Runway's rollups add each bucket independently.
    input_tokens = input_full if headless_input else max(input_full - cache_read - cache_create, 0)
    output_tokens = max(output_full - reasoning, 0)

    ticks = raw.get("costUsdTicks")
    if ticks is None:
        ticks = raw.get("cost_usd_ticks")
    if ticks is None:
        ticks = raw.get("total_cost_usd_ticks")
    cost_partial = bool(raw.get("costIsPartial", raw.get("cost_is_partial", False)))
    cost_usd = None
    if (
        not usage_incomplete
        and not cost_partial
        and _nonnegative_number(ticks)
        and ticks <= _MAX_COUNTER
    ):
        cost_usd = float(ticks) / 10_000_000_000
    # Headless projection uses a complete floating-point per-model cost.
    if cost_usd is None and not usage_incomplete and not cost_partial:
        candidate = raw.get("costUSD")
        if candidate is None:
            candidate = raw.get("cost_usd")
        if candidate is None:
            candidate = raw.get("total_cost_usd")
        if _nonnegative_number(candidate):
            cost_usd = float(candidate)

    if (
        not any((input_tokens, cache_read, cache_create, output_tokens, reasoning))
        and cost_usd is None
    ):
        return None
    return UsageEventPush(
        provider_id="xai",
        source_app=XAI_CLI,
        account_id=account_id,
        event_id=f"xai|grok|{session_id}|{prompt_id}|{model}",
        ts=ts.isoformat(),
        model_id=model or "unknown",
        session_id=session_id,
        cwd=cwd,
        latency_ms=elapsed_ms,
        tokens_input=input_tokens,
        tokens_output=output_tokens,
        tokens_cache_read=cache_read,
        tokens_cache_create=cache_create,
        tokens_reasoning=reasoning,
        tool_calls=0,
        effort=None,
        cost_usd=cost_usd,
    )


def _read_agent_host_meta(meta_path: Path) -> tuple[str | None, str | None]:
    """Read workspace path and optional session ID from sibling ``meta.json``."""
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError):
        return None, None
    if not isinstance(meta, dict):
        return None, None
    cwd: str | None = None
    workspace_paths = meta.get("workspacePaths", meta.get("workspace_paths"))
    if isinstance(workspace_paths, list) and workspace_paths:
        first = workspace_paths[0]
        if isinstance(first, str) and first.strip():
            cwd = first.strip()
    raw_sid = meta.get("sessionId", meta.get("session_id"))
    sid = raw_sid.strip() if isinstance(raw_sid, str) and raw_sid.strip() else None
    return cwd, sid


def _extract_agent_host_turns(payload: Any) -> list[Any]:
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        for key in ("turns", "records", "entries", "usage"):
            val = payload.get(key)
            if isinstance(val, list):
                return val
        if any(k in payload for k in ("turnId", "turn_id", "endedAt", "ended_at")):
            return [payload]
    return []


def _parse_agent_host_usage_file(
    path: Path,
    *,
    account_id: str,
    cutoff: datetime,
) -> list[UsageEventPush]:
    """Extract completed turns from Grok Build 2.x ``agent-host/sessions/*/usage.json``."""
    try:
        payload = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError):
        return []

    cwd, meta_sid = _read_agent_host_meta(path.parent / "meta.json")
    default_sid = path.parent.name
    if isinstance(payload, dict):
        raw_sid = payload.get("sessionId", payload.get("session_id"))
        if isinstance(raw_sid, str) and raw_sid.strip():
            default_sid = raw_sid.strip()
        elif meta_sid:
            default_sid = meta_sid
    elif meta_sid:
        default_sid = meta_sid

    events: list[UsageEventPush] = []
    for turn in _extract_agent_host_turns(payload):
        if not isinstance(turn, dict):
            continue
        ts = _parse_timestamp(turn.get("endedAt", turn.get("ended_at")))
        if ts is None or ts <= cutoff:
            continue

        raw_turn_id = turn.get("turnId") or turn.get("turn_id")
        if isinstance(raw_turn_id, str) and raw_turn_id.strip():
            prompt_id = raw_turn_id.strip()
        elif isinstance(turn.get("turnNumber"), int) and not isinstance(
            turn.get("turnNumber"), bool
        ):
            prompt_id = f"turn-{turn['turnNumber']}"
        else:
            continue

        raw_turn_sid = turn.get("sessionId", turn.get("session_id"))
        session_id = (
            raw_turn_sid.strip()
            if isinstance(raw_turn_sid, str) and raw_turn_sid.strip()
            else default_sid
        )
        raw_primary = (
            turn.get("primaryModelId")
            or turn.get("primary_model_id")
            or turn.get("modelId")
            or turn.get("model_id")
        )
        fallback_model = (
            raw_primary.strip()
            if isinstance(raw_primary, str) and raw_primary.strip()
            else "unknown"
        )
        incomplete = bool(turn.get("usageIsIncomplete", turn.get("usage_is_incomplete", False)))
        elapsed = turn.get("elapsedMs", turn.get("elapsed_ms"))
        elapsed_ms = (
            int(elapsed) if _nonnegative_number(elapsed) and elapsed <= _MAX_COUNTER else None
        )

        model_usage = turn.get("modelUsage", turn.get("model_usage"))
        if isinstance(model_usage, dict) and model_usage:
            for model, row in model_usage.items():
                if isinstance(model, str) and model.strip():
                    event = _usage_row(
                        row,
                        model=model.strip(),
                        usage_incomplete=incomplete,
                        session_id=session_id,
                        prompt_id=prompt_id,
                        account_id=account_id,
                        ts=ts,
                        cwd=cwd,
                        elapsed_ms=elapsed_ms,
                    )
                    if event is not None:
                        events.append(event)
        else:
            event = _usage_row(
                turn,
                model=fallback_model,
                usage_incomplete=incomplete,
                session_id=session_id,
                prompt_id=prompt_id,
                account_id=account_id,
                ts=ts,
                cwd=cwd,
                elapsed_ms=elapsed_ms,
            )
            if event is not None:
                events.append(event)
    return events


def parse_xai_events(
    paths: list[Path],
    *,
    account_id: str,
    since: datetime,
    canonical_hints: dict[str, dict[str, str]] | None = None,  # noqa: ARG001
) -> list[UsageEventPush]:
    """Parse completed Grok CLI turns from ``updates.jsonl`` and ``usage.json`` files.

    Retains a one-second watermark overlap. Stable session/turn/model IDs make
    overlap replays safe for server-side deduplication.
    """
    events: list[UsageEventPush] = []
    cutoff = since - timedelta(seconds=1)
    for path in paths:
        if path.name == "usage.json":
            events.extend(_parse_agent_host_usage_file(path, account_id=account_id, cutoff=cutoff))
            continue
        try:
            fallback_ts = datetime.fromtimestamp(path.stat().st_mtime, tz=UTC)
            encoded_cwd = path.parent.parent.name
            cwd = unquote(encoded_cwd) if encoded_cwd else None
            path_session_id = path.parent.name
            with path.open(encoding="utf-8", errors="replace") as stream:
                # Tool-result updates can be very large. Only turn/model
                # notifications need JSON decoding for usage extraction.
                lines = [line for line in stream if '"sessionUpdate"' in line]
        except (OSError, ValueError):
            continue

        current_model = "unknown"
        skipped = 0
        for line in lines:
            try:
                envelope = json.loads(line)
                if not isinstance(envelope, dict):
                    raise ValueError("not a JSON object")
                params = envelope.get("params")
                if isinstance(params, dict):
                    update = params.get("update")
                    session_id = str(params.get("sessionId") or path_session_id)
                else:
                    update = envelope.get("update")
                    session_id = str(envelope.get("sessionId") or path_session_id)
                if not isinstance(update, dict):
                    continue

                kind = update.get("sessionUpdate")
                if kind == "model_changed":
                    model_id = update.get("model_id") or update.get("modelId")
                    if isinstance(model_id, str) and model_id.strip():
                        current_model = model_id.strip()
                    continue
                if kind != "turn_completed":
                    continue

                prompt_id = update.get("prompt_id") or update.get("promptId")
                usage = update.get("usage")
                if not isinstance(prompt_id, str) or not prompt_id or not isinstance(usage, dict):
                    continue
                ts = _timestamp(envelope.get("timestamp"), fallback_ts)
                if ts <= cutoff:
                    continue
                incomplete = bool(
                    usage.get("usageIsIncomplete", usage.get("usage_is_incomplete", False))
                )
                elapsed = update.get("elapsed_ms", update.get("elapsedMs"))
                elapsed_ms = (
                    int(elapsed)
                    if _nonnegative_number(elapsed) and elapsed <= _MAX_COUNTER
                    else None
                )
                model_usage = usage.get("modelUsage", usage.get("model_usage"))
                turn_events: list[UsageEventPush] = []
                if isinstance(model_usage, dict) and model_usage:
                    for model, row in model_usage.items():
                        if isinstance(model, str) and model.strip():
                            event = _usage_row(
                                row,
                                model=model.strip(),
                                usage_incomplete=incomplete,
                                session_id=session_id,
                                prompt_id=prompt_id,
                                account_id=account_id,
                                ts=ts,
                                cwd=cwd,
                                elapsed_ms=elapsed_ms,
                            )
                            if event is not None:
                                turn_events.append(event)
                if not turn_events:
                    event = _usage_row(
                        usage,
                        model=current_model,
                        usage_incomplete=incomplete,
                        session_id=session_id,
                        prompt_id=prompt_id,
                        account_id=account_id,
                        ts=ts,
                        cwd=cwd,
                        elapsed_ms=elapsed_ms,
                    )
                    if event is not None:
                        turn_events.append(event)
                events.extend(turn_events)
            except Exception:
                # An unterminated last line is still being written: the next
                # cycle reads it again, so it is not counted as skipped.
                skipped += line.endswith("\n")
        if skipped:
            logger.warning(
                "Skipped %d unreadable record(s) in %s/%s", skipped, path_session_id, path.name
            )
    return events
