"""Scoped, revocable API keys (issue #997).

A scoped key is an alternative to ``ADMIN_API_KEY`` for a consumer that only
needs to read usage. Only the SHA-256 of the secret is stored. Secrets are
256-bit random tokens, so a fast hash is enough: there is nothing to
brute-force, and lookup by hash keeps verification a single indexed query.

Every request re-reads the row (no in-process cache), so revoking a key takes
effect on the next request.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
from datetime import UTC, datetime, timedelta

from sqlmodel import Session, col, select

from app.models.db import ApiKey

logger = logging.getLogger(__name__)

USAGE_READ = "usage:read"
SCOPES: frozenset[str] = frozenset({USAGE_READ})

# Visible marker so a leaked key is recognizable (and greppable) as Runway's.
KEY_PREFIX = "rwy_"
# How many characters of the secret the list view shows to tell keys apart.
_DISPLAY_CHARS = len(KEY_PREFIX) + 6

# A poller calling every few seconds must not turn every read into a write
# on the single-writer SQLite database.
LAST_USED_RESOLUTION = timedelta(minutes=1)


def hash_key(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


class DuplicateKeyNameError(ValueError):
    """An active key already has this name, so ``api-key:<name>`` would be ambiguous."""


def create(session: Session, *, name: str, scope: str) -> tuple[ApiKey, str]:
    """Persist a new key and return ``(row, plaintext)``. The plaintext is not stored.

    Names are unique among active keys: the name is how a request is attributed.
    A revoked key's name can be reused.
    """
    if scope not in SCOPES:
        raise ValueError(f"unknown scope {scope!r}")
    taken = session.exec(
        select(ApiKey.id).where(ApiKey.name == name, col(ApiKey.revoked_at).is_(None))
    ).first()
    if taken is not None:
        raise DuplicateKeyNameError(name)
    secret = KEY_PREFIX + secrets.token_urlsafe(32)
    row = ApiKey(name=name, scope=scope, key_hash=hash_key(secret), prefix=secret[:_DISPLAY_CHARS])
    session.add(row)
    session.commit()
    session.refresh(row)
    return row, secret


def list_keys(session: Session) -> list[ApiKey]:
    return list(session.exec(select(ApiKey).order_by(col(ApiKey.created_at).desc())).all())


def revoke(session: Session, key_id: int) -> ApiKey | None:
    """Mark a key revoked. Idempotent; returns ``None`` when no such key exists."""
    row = session.get(ApiKey, key_id)
    if row is None:
        return None
    if row.revoked_at is None:
        row.revoked_at = datetime.now(UTC)
        session.add(row)
        session.commit()
        session.refresh(row)
    return row


def authenticate(
    session: Session,
    secret: str | None,
    scope: str,
    *,
    touch: bool = True,
) -> ApiKey | None:
    """Return the active key matching *secret* that grants *scope*, else ``None``.

    Records ``last_used_at`` (at most once per ``LAST_USED_RESOLUTION``) on a
    best-effort basis: a failed write never fails the read it accompanies.
    """
    if not secret or not secret.startswith(KEY_PREFIX):
        return None
    digest = hash_key(secret)
    row = session.exec(select(ApiKey).where(ApiKey.key_hash == digest)).first()
    # The indexed lookup already matched on the digest, and a timing leak about a
    # SHA-256 of a 256-bit secret reveals nothing usable; the constant-time compare
    # is belt and braces, kept so verification never rests on `==` (#997).
    if row is None or not hmac.compare_digest(row.key_hash, digest):
        return None
    if row.revoked_at is not None or row.scope != scope:
        return None
    if touch:
        _touch(session, row)
    return row


def _touch(session: Session, row: ApiKey) -> None:
    now = datetime.now(UTC)
    if row.last_used_at is not None and now - row.last_used_at < LAST_USED_RESOLUTION:
        return
    try:
        row.last_used_at = now
        session.add(row)
        session.commit()
    except Exception:
        session.rollback()
        logger.warning("api key: could not record last_used_at", exc_info=True)
