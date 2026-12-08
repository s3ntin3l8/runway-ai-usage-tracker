"""Fires Discord/Slack webhooks when a credential's Token Health status
turns bad (expired or invalid) and re-arms once it recovers.

Token Health (`app.services.token_health`) is computed fresh on every call
and never persisted; its ``invalid`` status comes from the in-memory
``auth_failures`` registry, which *any* successful collect clears. A single
healthy observation is therefore not proof the credential is actually
fixed — see ``_rearm_window_seconds`` / ``WebhookCredentialAlert.healthy_since``.
"""

import asyncio
import logging
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

import httpx
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app.core.utils import has_refresh_credential
from app.models.db import ProviderConfig, SystemConfig, WebhookConfig, WebhookCredentialAlert
from app.services.account_identity import resolve_account_id
from app.services.source_controls_rev import reserve_source_writes
from app.services.token_health import (
    build_accounts_by_provider,
    is_flagged,
    token_health_service,
    underlying_account,
)
from app.services.webhooks import (
    credential_discord_payload,
    credential_slack_payload,
    post_payload,
    scope_matches,
)

logger = logging.getLogger(__name__)

# A single healthy Token Health observation must not re-arm an alert (see
# module docstring) — hold healthy for at least two poll cycles before
# clearing. BackgroundPoller's own default interval, used when no
# system_config override is set.
_DEFAULT_POLL_INTERVAL_SECONDS = 900
# Absolute floor regardless of how short the configured poll interval is.
_REARM_FLOOR_SECONDS = 1800

# The server is guaranteed single-process (see app/main.py's `uvicorn.run`
# comment), so every overlapping `poll_now()` call — a scheduled tick racing
# a `POST /force-collect` — runs on the same event loop. This lock serializes
# the dedup-row read-then-write critical section of `check_credential_alerts`
# (see that function's docstring for its exact scope), closing the race
# described in `_commit_step`'s docstring.
_check_lock = asyncio.Lock()


def _rearm_window_seconds(session: Session) -> int:
    """At least two poll cycles, so one good tick can't re-arm by itself.

    Mirrors `BackgroundPoller._compute_effective_interval`'s global-default
    lookup — a per-provider `poll_interval_seconds` override only shortens
    that provider's own re-fetch cadence, not the cycle `poll_now()` (and
    thus this check) runs on, so it isn't part of this estimate.

    Ends the session's transaction (rolls back), so call it with nothing pending.
    """
    sys_cfg = session.exec(select(SystemConfig)).first()
    interval = (
        sys_cfg.default_poll_interval_seconds
        if sys_cfg and sys_cfg.default_poll_interval_seconds
        else _DEFAULT_POLL_INTERVAL_SECONDS
    )
    session.rollback()
    return max(_REARM_FLOOR_SECONDS, 2 * interval)


def _as_utc(dt: datetime) -> datetime:
    """SQLite drops tzinfo on round-trip; UTCDateTime's coercion only runs on
    Pydantic validation, not on ORM-hydrated reads (see app/models/utc_datetime.py)."""
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


_ALERT_SEVERITY = {"failing": 0, "expired": 1, "invalid": 2}


def _worst_status(a: str | None, b: str) -> str:
    if a is None:
        return b
    return max(a, b, key=lambda s: _ALERT_SEVERITY.get(s, 1))


def _note_bad_row(state: dict[str, Any], row: dict[str, Any]) -> None:
    """Fold one bad row into its account's state: the worst status wins, and the detail row
    is the one that earned it."""
    previous = state["status"]
    state["bad"] = True
    state["status"] = _worst_status(previous, row["status"])
    if state["detail"] is None or _ALERT_SEVERITY.get(row["status"], 1) > _ALERT_SEVERITY.get(
        previous, 1
    ):
        state["detail"] = row


def _commit_step(session: Session, context: str) -> None:
    """Commit one webhook's dedup-row change immediately, rather than batching
    the whole cycle into one commit.

    `_check_lock` now serializes overlapping `check_credential_alerts` cycles
    (force-collect racing a scheduled tick), so the same-process race that
    used to let two cycles insert the same `(webhook_id, provider_id,
    account_id)` dedup row can no longer happen — the `IntegrityError` catch
    below is defense-in-depth, not the primary guard. Per-step commits are
    still worth keeping regardless: they keep a losing write's blast radius
    to *this* row rather than the whole cycle, and they keep any single write
    from staying open across the next iteration's `httpx` await (SQLAlchemy
    autoflush would otherwise upgrade the connection to a held write lock for
    the duration of that request).
    """
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        logger.debug(f"Credential alert dedup race, skipping this tick: {context}")


def _load_alert_targets(
    session: Session,
) -> tuple[list[WebhookConfig], dict[tuple[str, str | None], str | None]]:
    """Opted-in webhooks (detached copies) and account labels; runs in a thread.

    Ends the read transaction, so none is open across the awaits that follow.
    """
    configs = [
        WebhookConfig(**row.model_dump())
        for row in session.exec(
            select(WebhookConfig).where(
                WebhookConfig.active == True,  # noqa: E712
                WebhookConfig.credential_alerts == True,  # noqa: E712
            )
        ).all()
    ]
    scope_labels: dict[tuple[str, str | None], str | None] = {}
    if configs:
        for r in session.exec(select(ProviderConfig)).all():
            scope_labels[(r.provider_id, r.account_id)] = r.account_label
    session.rollback()
    return configs, scope_labels


def _planned_change(
    alert: WebhookCredentialAlert | None,
    *,
    healthy: bool,
    status: str,
    rearm_cutoff: datetime,
) -> Literal["start_rearm", "rearm", "escalate", "deliver"] | None:
    """What this cycle does with one dedup row; None when it stays as it is."""
    if alert is None:
        return None if healthy else "deliver"
    if healthy:
        if alert.healthy_since is None:
            return "start_rearm"
        return "rearm" if _as_utc(alert.healthy_since) <= rearm_cutoff else None
    # Already alerted for this bad episode: only escalate, and stop any re-arm.
    worse = _ALERT_SEVERITY.get(status, 1) > _ALERT_SEVERITY.get(alert.status, 1)
    return "escalate" if worse or alert.healthy_since is not None else None


def _update_alert(
    session: Session,
    key: tuple[int, str, str],
    *,
    healthy: bool,
    status: str,
    now: datetime,
    rearm_cutoff: datetime,
    context: str,
) -> bool:
    """Advance one dedup row for this cycle; True when an alert has to be delivered.

    Runs in a thread and leaves no transaction open.
    """
    webhook_id, provider, account_id = key
    lookup = select(WebhookCredentialAlert).where(
        WebhookCredentialAlert.webhook_id == webhook_id,
        WebhookCredentialAlert.provider_id == provider,
        WebhookCredentialAlert.account_id == account_id,
    )
    # Most cycles change nothing: look first, and take the writer only when there is a row to
    # advance. It must precede the read that is written from (a read snapshot cannot upgrade).
    change = _planned_change(
        session.exec(lookup).first(), healthy=healthy, status=status, rearm_cutoff=rearm_cutoff
    )
    session.rollback()
    if change is None or change == "deliver":
        return change == "deliver"

    reserve_source_writes(session)
    alert = session.exec(lookup).first()
    change = _planned_change(alert, healthy=healthy, status=status, rearm_cutoff=rearm_cutoff)
    if alert is not None:
        if change == "start_rearm":
            alert.healthy_since = now
            session.add(alert)
        elif change == "rearm":
            session.delete(alert)
        elif change == "escalate":
            alert.healthy_since = None
            if _ALERT_SEVERITY.get(status, 1) > _ALERT_SEVERITY.get(alert.status, 1):
                alert.status = status
            session.add(alert)
    _commit_step(session, context)
    return change == "deliver"  # the row was deleted since the first look


def _record_alert(session: Session, alert: WebhookCredentialAlert, context: str) -> None:
    session.add(alert)
    _commit_step(session, context)


def _is_alert_bad(row: dict[str, Any], accounts_by_provider: dict[str, set[str]]) -> bool:
    """A row is bad enough to alert on: rejected, or expired with no way to
    recover on its own.

    A rollable (refresh_token-bearing) expired row is normally a benign
    OAuth rollover in progress: `TokenAutoRefresher` re-rolls it before it
    goes stale. But `TokenAutoRefresher.refresh_due` only logs a refresh
    failure — it never flags `auth_failures` — and `_apply_invalid` only
    promotes `valid`/`unknown` rows, never an already-`expired` one. So a
    permanently dead credential (a revoked refresh_token) would otherwise
    sit at `expired` forever without ever alerting. Fall back to `is_flagged`
    directly: a live collection attempt against this account failing with
    401/403 sets the same `auth_failures` flag `_apply_invalid` reads,
    regardless of what it did to this row's status.
    """
    if row["status"] in ("invalid", "failing"):
        return True
    if row["status"] != "expired" or row.get("redundant"):
        return False
    rollable = has_refresh_credential(row.get("token_types", []))
    if not rollable:
        return True
    if is_flagged(row, accounts_by_provider):
        return True
    return _machine_renewal_overdue(row)


# An idle CLI lets its access token lapse and renews it on next use, which is normal for a
# day or two. A login its machine hasn't renewed for this long is effectively abandoned.
MACHINE_RENEWAL_GRACE = timedelta(days=3)


def _machine_renewal_overdue(row: dict[str, Any]) -> bool:
    """A machine-renewed login (the server must not refresh it) expired for too long."""
    if not row.get("machine_renewed") or not row.get("expires_at"):
        return False
    try:
        expired_at = datetime.fromisoformat(row["expires_at"])
    except (TypeError, ValueError):
        return False
    return datetime.now(UTC) - expired_at > MACHINE_RENEWAL_GRACE


async def check_credential_alerts(session: Session) -> None:
    """Evaluate Token Health and fire/re-arm credential-health webhooks.

    `_check_lock` is scoped to the dedup-row critical section only — the
    `for (provider, account_id) ... for config in configs:` double loop
    below and everything inside it — not the whole function. Everything
    above that point (the `configs`/`scope_labels` queries, the Token
    Health fetch, and the `keys` classification built from it) is read-only
    with respect to `WebhookCredentialAlert` — the table the race actually
    threatens — and doesn't need to serialize against another cycle. The
    one row that *is* racy, `alert = session.exec(...)` below, is queried
    fresh on every loop iteration, strictly after the lock is acquired, so
    narrowing the lock to start here doesn't reopen the read-then-write gap
    it exists to close.

    (Contrast `webhooks.check_and_fire`: there, the racy
    `WebhookConfig.last_fired_at` is loaded once *before* its loop, not
    re-queried per iteration, so narrowing that lock the same way would
    require an explicit per-iteration `session.refresh()` to stay correct —
    a bigger structural change. It keeps the coarser whole-body lock
    instead.)
    """
    configs, scope_labels = await asyncio.to_thread(_load_alert_targets, session)
    if not configs:
        return  # nothing opted in — skip the Token Health scan entirely

    rows = await token_health_service.get_health()
    # Unassigned sources have no account to notify; Token Health still shows
    # them with an explicit Fleet assignment link.
    rows = [row for row in rows if not row.get("assignment_pending")]
    if not rows:
        return
    accounts_by_provider = build_accounts_by_provider(rows)

    # (provider, resolved_account_id) -> classification state built up
    # across every Token Health row that maps to that identity.
    keys: dict[tuple[str, str], dict[str, Any]] = {}
    for row in rows:
        if row.get("identity_pending"):
            # Pending sources remain visible in Token Health, but cannot be
            # matched safely to account-scoped webhooks until identity verifies.
            continue
        provider = row["provider"]
        underlying = underlying_account(row["account_id"])
        # Synthetic rows the service builds itself (`server`, in
        # particular) carry no account_label of their own — fall back to
        # the same provider_configs label `scope_labels` uses, so a
        # `default`-scoped webhook whose account has an email label still
        # matches a server-discovered credential for that account, the
        # same way it already matches cards for it (see
        # `scope_matches`'s docstring).
        label = row.get("account_label") or scope_labels.get((provider, underlying))
        resolved = resolve_account_id(provider, underlying, label)
        state = keys.setdefault(
            (provider, resolved),
            {"bad": False, "healthy": False, "status": None, "detail": None},
        )
        if _is_alert_bad(row, accounts_by_provider):
            _note_bad_row(state, row)
        # Deliberately broader than token_health's own redundancy math,
        # which excludes "_assumed" (config/env, no real expiry) rows as
        # evidence — here, any non-bad valid/expiring sibling is enough
        # to hold off an alert, since the goal is "don't page while
        # collection still works."
        if row["status"] in ("valid", "expiring"):
            state["healthy"] = True

    if not keys:
        return

    now = datetime.now(UTC)
    rearm_window = await asyncio.to_thread(_rearm_window_seconds, session)
    rearm_cutoff = now - timedelta(seconds=rearm_window)

    async with _check_lock, httpx.AsyncClient(timeout=5.0) as client:
        for (provider, account_id), state in keys.items():
            # bad+healthy both true (a working credential alongside a
            # stale one) and neither true (only unknown/redundant/
            # rollable rows) are both left alone: a healthy sibling means
            # collection still works for this account, so a stale/
            # rejected credential beside it isn't blocking anything and
            # shouldn't page.
            if state["bad"] and not state["healthy"]:
                classification = "bad"
            elif state["healthy"] and not state["bad"]:
                classification = "healthy"
            else:
                continue

            for config in configs:
                # SQLModel types primary keys as `int | None` (None until the
                # row is flushed), so narrow once here: a config with no id
                # can't be the FK target of an alert row. Type-system-only
                # guard — `configs` is a flushed select above, so this branch
                # is unreachable unless an un-persisted config is ever added.
                if config.id is None:
                    continue
                config_id = config.id
                scope_label = scope_labels.get((config.provider_id, config.account_id))
                if not scope_matches(config, provider, account_id, scope_label):
                    continue

                context = f"webhook {config_id} ({provider}/{account_id})"
                needs_delivery = await asyncio.to_thread(
                    _update_alert,
                    session,
                    (config_id, provider, account_id),
                    healthy=classification == "healthy",
                    status=state["status"],
                    now=now,
                    rearm_cutoff=rearm_cutoff,
                    context=context,
                )
                if not needs_delivery:
                    continue

                detail = state["detail"] or {}
                payload_kwargs = {
                    "provider_id": provider,
                    "account_label": detail.get("account_label"),
                    "account_id": account_id,
                    "status": state["status"],
                    "source_name": detail.get("source_name"),
                }
                payload = (
                    credential_discord_payload(**payload_kwargs)
                    if config.channel == "discord"
                    else credential_slack_payload(**payload_kwargs)
                )
                try:
                    await post_payload(client, config, payload)
                except Exception as e:
                    logger.error(f"Credential alert delivery failed for {context}: {e}")
                    continue

                await asyncio.to_thread(
                    _record_alert,
                    session,
                    WebhookCredentialAlert(
                        webhook_id=config_id,
                        provider_id=provider,
                        account_id=account_id,
                        status=state["status"],
                        fired_at=now,
                    ),
                    context,
                )
                logger.info(f"Credential alert fired: {context} ({state['status']})")
