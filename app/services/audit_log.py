"""Helper for recording admin-mutation events into `audit_log`.

Closes audit finding S7 + R9. Every successful state-changing call on
the admin surface (sidecar pause/resume/delete/patch and similar)
appends one row here, so an operator looking at "who paused this
sidecar last Tuesday?" has a primary source instead of guessing from
container stdout.

Designed to be call-site-quiet: one line per mutation, fire-and-forget
semantics. Failures to record an audit row are logged but never block
the mutation itself — the source-of-truth state has already been
written by the time we get here.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from collections.abc import Mapping
from typing import Any

from fastapi import Request
from sqlalchemy.exc import OperationalError
from sqlmodel import Session

from app.core.utils import scrub_log
from app.models.db import AuditLog

logger = logging.getLogger(__name__)


def _is_stale_snapshot(exc: OperationalError) -> bool:
    """SQLite refused to upgrade a read snapshot; waiting would not have helped."""
    return getattr(exc.orig, "sqlite_errorcode", None) == sqlite3.SQLITE_BUSY_SNAPSHOT


def resolve_actor(request: Request) -> str:
    """Best-effort identifier for the caller. Set by `require_admin_key`."""
    return getattr(request.state, "admin_actor", None) or "unknown"


def resolve_source_ip(request: Request) -> str | None:
    if request.client:
        return request.client.host
    return None


def changed_fields(before: Mapping[str, Any], after: Mapping[str, Any]) -> list[str]:
    """Names (never values) of the fields that differ between two snapshots."""
    return sorted(name for name, value in after.items() if before.get(name) != value)


def record(
    session: Session,
    request: Request,
    *,
    action: str,
    target_id: str | None,
    payload: dict[str, Any] | None = None,
) -> None:
    """Append one audit row in its own savepoint so a logging failure
    can't poison the outer transaction.
    """
    # Structured attribution comes from the AuthResult stashed by
    # require_admin_key (issue #103); fall back to the legacy actor string
    # for callers that never passed through the gate.
    auth = getattr(request.state, "auth", None)
    actor_type = getattr(auth, "actor_type", None)
    actor_meta = getattr(auth, "actor_meta", None)
    record_as(
        session,
        actor=resolve_actor(request),
        actor_type=actor_type,
        actor_meta=actor_meta,
        source_ip=resolve_source_ip(request),
        action=action,
        target_id=target_id,
        payload=payload,
    )


def record_as(
    session: Session,
    *,
    actor: str,
    actor_type: str | None = None,
    actor_meta: dict[str, Any] | None = None,
    source_ip: str | None = None,
    action: str,
    target_id: str | None,
    payload: dict[str, Any] | None = None,
) -> None:
    """Same write as `record`, for a caller with no `Request` to pull
    attribution from — a background job (e.g. a Data Health fix) that
    knows its own actor identity directly.
    """

    def _write() -> None:
        with session.begin_nested():
            session.add(
                AuditLog(
                    actor=actor,
                    actor_type=actor_type,
                    actor_meta_json=(
                        json.dumps(actor_meta, separators=(",", ":")) if actor_meta else None
                    ),
                    source_ip=source_ip,
                    action=action,
                    target_id=target_id,
                    payload_json=json.dumps(payload, separators=(",", ":")) if payload else None,
                )
            )
            session.flush()
        session.commit()

    try:
        try:
            _write()
        except OperationalError as exc:
            if not _is_stale_snapshot(exc):
                raise
            # The caller read after its own commit and another connection has written
            # since. SQLite only refuses a transaction that wrote nothing yet, so ending
            # it is safe. A caller's unflushed change fails before the savepoint instead:
            # the session is then invalid, this commit raises, and the row is only logged.
            session.commit()
            _write()
    except Exception as exc:  # noqa: BLE001 — never let logging break the caller
        logger.warning(
            "audit_log write failed for action=%s target=%s: %s",
            scrub_log(action),
            scrub_log(target_id),
            exc,
        )
