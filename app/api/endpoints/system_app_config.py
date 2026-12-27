import asyncio
import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from app.core.config import settings
from app.core.db import get_session
from app.core.rate_limit import limiter
from app.core.security import require_admin_key
from app.models.db import (
    SystemConfig,
)
from app.services import audit_log
from app.services.claude_cloud_setting import (
    apply_claude_cloud_collector_setting,
    claude_cloud_collector_enabled,
)
from app.services.project_label import WORKTREE_CONTAINERS, clean_worktree_patterns
from app.services.worktree_patterns import (
    invalidate_worktree_patterns,
    parse_stored_patterns,
)

router = APIRouter()


class _AppConfigUpdate(BaseModel):
    browser_preference: str | None = None
    default_poll_interval_seconds: int | None = None  # 0 = clear override
    # IANA tz name (e.g. "Europe/Berlin"); "" or null = clear override (use TZ env / browser detect)
    user_timezone: str | None = None
    # Sidecar update channel: stable (default), beta, or edge; "" = stable.
    sidecar_update_channel: str | None = None
    # Fleet-wide opt-in: when true, sidecars self-install available updates.
    sidecar_auto_update: bool | None = None
    # Fleet-wide default: keep-alive on for every sidecar without its own override.
    sidecar_keep_alive_default: bool | None = None
    # Fleet-wide default: opt-in to configure ~/.claude/settings.json telemetry for sidecars.
    sidecar_claude_telemetry_default: bool | None = None
    # Claude cloud-runner collector switch; null leaves it as it is (the env default applies
    # until a value is stored).
    claude_cloud_collector_enabled: bool | None = None
    # Extra worktree directory patterns for project labels (added to the built-ins);
    # [] clears them, null leaves them as they are.
    worktree_patterns: list[str] | None = Field(default=None, max_length=200)


class _DashboardLayout(BaseModel):
    # An omitted field keeps its stored value: each page writes only its own order.
    provider_order: list[str] | None = None  # provider ids (Settings)
    account_order: list[str] | None = None  # "provider:account" keys (Home)
    card_orders: dict[str, list[str]] | None = None


def _split_order(order: list[str]) -> tuple[list[str], list[str]]:
    """Split a shared-field order into (provider ids, "provider:account" keys)."""
    return [k for k in order if ":" not in k], [k for k in order if ":" in k]


def _stored_layout(cfg: SystemConfig | None) -> dict[str, Any]:
    """The persisted layout, with values from the old shared field sorted by form."""
    try:
        parsed = json.loads((cfg.dashboard_layout_json if cfg else None) or "{}")
    except json.JSONDecodeError:
        parsed = {}
    providers, accounts = _split_order(parsed.get("provider_order") or [])
    return {
        "provider_order": providers,
        "account_order": parsed.get("account_order", accounts) or [],
        "card_orders": parsed.get("card_orders") or {},
    }


@router.get("/app-config", dependencies=[Depends(require_admin_key)])
@limiter.limit("30/minute")
def get_app_config(request: Request, session: Session = Depends(get_session)) -> dict:
    """Return global application configuration."""
    cfg = session.exec(select(SystemConfig)).first()
    return {
        "browser_preference": (cfg.browser_preference if cfg else None)
        or settings.BROWSER_PREFERENCE,
        "default_poll_interval_seconds": cfg.default_poll_interval_seconds if cfg else None,
        "user_timezone": cfg.user_timezone if cfg else None,
        "sidecar_update_channel": (cfg.sidecar_update_channel if cfg else None) or "stable",
        "sidecar_auto_update": bool(cfg.sidecar_auto_update) if cfg else False,
        "sidecar_keep_alive_default": bool(cfg.sidecar_keep_alive_default) if cfg else False,
        "sidecar_claude_telemetry_default": (
            bool(cfg.sidecar_claude_telemetry_default) if cfg else False
        ),
        # The stored switch (null = none stored) and the value in effect.
        "claude_cloud_collector_enabled": (cfg.claude_cloud_collector_enabled if cfg else None),
        "claude_cloud_collector_effective": claude_cloud_collector_enabled(session),
        "worktree_patterns": list(
            parse_stored_patterns(cfg.worktree_patterns_json if cfg else None)
        ),
        "worktree_builtin_patterns": list(WORKTREE_CONTAINERS),
        "env_timezone": settings.env_timezone,
    }


def _audit_snapshot(cfg: SystemConfig) -> dict[str, Any]:
    """The stored settings by API field name, to tell which of them a PUT changed."""
    return {
        "browser_preference": cfg.browser_preference,
        "default_poll_interval_seconds": cfg.default_poll_interval_seconds,
        "user_timezone": cfg.user_timezone,
        "sidecar_update_channel": cfg.sidecar_update_channel,
        "sidecar_auto_update": bool(cfg.sidecar_auto_update),
        "sidecar_keep_alive_default": bool(cfg.sidecar_keep_alive_default),
        "sidecar_claude_telemetry_default": bool(cfg.sidecar_claude_telemetry_default),
        "claude_cloud_collector_enabled": cfg.claude_cloud_collector_enabled,
        "worktree_patterns": cfg.worktree_patterns_json,
    }


@router.put("/app-config")
@limiter.limit("10/minute")
async def upsert_app_config(
    request: Request,
    body: _AppConfigUpdate,
    session: Session = Depends(get_session),
    _auth: None = Depends(require_admin_key),
) -> dict:
    """Update global application configuration."""

    def _save_config() -> Any:
        cfg = session.exec(select(SystemConfig)).first()
        if cfg is None:
            cfg = SystemConfig()
            session.add(cfg)
        before = _audit_snapshot(cfg)
        if body.browser_preference is not None:
            cfg.browser_preference = body.browser_preference or None
        if body.default_poll_interval_seconds is not None:
            cfg.default_poll_interval_seconds = (
                body.default_poll_interval_seconds
                if body.default_poll_interval_seconds > 0
                else None
            )
        if body.user_timezone is not None:
            if body.user_timezone == "":
                cfg.user_timezone = None
            else:
                from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

                try:
                    ZoneInfo(body.user_timezone)
                except (ZoneInfoNotFoundError, ValueError) as e:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Invalid IANA timezone: {body.user_timezone!r}",
                    ) from e
                cfg.user_timezone = body.user_timezone
            # resolve_user_tz() and every period-boundary-dependent response
            # (/fleet, /global-stats, /top-*, /forecast) cache their output — a
            # tz change must take effect immediately, not wait out the TTL.
            from app.core.cache import cache_clear

            cache_clear()
        if body.sidecar_update_channel is not None:
            channel = body.sidecar_update_channel.strip().lower()
            if channel in ("", "stable"):
                cfg.sidecar_update_channel = None
            elif channel == "edge":
                cfg.sidecar_update_channel = "edge"
            elif channel == "beta":
                cfg.sidecar_update_channel = "beta"
            else:
                raise HTTPException(
                    status_code=400,
                    detail=f"Invalid update channel: {body.sidecar_update_channel!r} (expected 'stable', 'beta', or 'edge')",
                )
        if body.sidecar_auto_update is not None:
            cfg.sidecar_auto_update = bool(body.sidecar_auto_update)
        if body.sidecar_keep_alive_default is not None:
            cfg.sidecar_keep_alive_default = bool(body.sidecar_keep_alive_default)
        if body.sidecar_claude_telemetry_default is not None:
            cfg.sidecar_claude_telemetry_default = bool(body.sidecar_claude_telemetry_default)
        cloud_changed = False
        if body.claude_cloud_collector_enabled is not None:
            cfg.claude_cloud_collector_enabled = bool(body.claude_cloud_collector_enabled)
            cloud_changed = True
        patterns_changed = False
        if body.worktree_patterns is not None:
            try:
                patterns = clean_worktree_patterns(body.worktree_patterns)
            except ValueError as e:
                raise HTTPException(status_code=400, detail=f"Invalid worktree pattern: {e}") from e
            cfg.worktree_patterns_json = json.dumps(patterns) if patterns else None
            patterns_changed = True
        changed = audit_log.changed_fields(before, _audit_snapshot(cfg))
        session.commit()
        audit_log.record(
            session,
            request,
            action="app_config.update",
            target_id="app",
            payload={"fields": changed},
        )
        return cloud_changed, patterns_changed

    cloud_changed, patterns_changed = await asyncio.to_thread(_save_config)
    if cloud_changed:
        # Apply the switch to the running collector; no restart. A cycle in flight is
        # cancelled by stop(); events and checkpoints stay.
        await apply_claude_cloud_collector_setting(
            getattr(request.app.state, "claude_cloud_collector", None),
            await asyncio.to_thread(claude_cloud_collector_enabled, session),
        )
    if patterns_changed:
        # Ingest labels events through the cached patterns; drop them so the
        # next event (and the next relabel scan) sees the new list.
        invalidate_worktree_patterns()

    # Wake poller so the new interval applies on the next tick rather than
    # waiting out the current sleep.
    from app.services.poller import poller

    poller.wake()
    return {"status": "saved"}


@router.get("/dashboard-layout", dependencies=[Depends(require_admin_key)])
@limiter.limit("30/minute")
def get_dashboard_layout(request: Request, session: Session = Depends(get_session)) -> dict:
    """Return the persisted dashboard layout. Empty default if unset."""
    return _stored_layout(session.exec(select(SystemConfig)).first())


@router.put("/dashboard-layout", dependencies=[Depends(require_admin_key)])
@limiter.limit("30/minute")
def put_dashboard_layout(
    request: Request,
    body: _DashboardLayout,
    session: Session = Depends(get_session),
) -> dict:
    """Update the dashboard layout for an authenticated administrator."""
    cfg = session.exec(select(SystemConfig)).first()
    if cfg is None:
        cfg = SystemConfig()
        session.add(cfg)
    layout = _stored_layout(cfg)
    if body.provider_order is not None:
        providers, accounts = _split_order(body.provider_order)
        # A client from before the split sends account keys in this field.
        if accounts and body.account_order is None:
            layout["account_order"] = accounts
        if providers or not accounts:
            layout["provider_order"] = providers
    if body.account_order is not None:
        layout["account_order"] = body.account_order
    if body.card_orders is not None:
        layout["card_orders"] = body.card_orders
    cfg.dashboard_layout_json = json.dumps(layout)
    session.commit()
    audit_log.record(session, request, action="dashboard.layout_update", target_id="dashboard")
    return {"status": "saved"}


__all__ = [
    "_AppConfigUpdate",
    "_DashboardLayout",
    "get_app_config",
    "get_dashboard_layout",
    "put_dashboard_layout",
    "upsert_app_config",
]
