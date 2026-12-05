"""Admin CRUD for scoped API keys (issue #997).

Every route requires the full admin auth: a scoped key can neither list nor
mint other keys. The plaintext secret is returned exactly once, by create.
"""

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlmodel import Session

from app.core.db import get_session
from app.core.rate_limit import limiter
from app.core.security import require_admin_key
from app.models.db import ApiKey
from app.models.utc_datetime import iso_utc
from app.services import api_keys, audit_log

router = APIRouter()


class _ApiKeyCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    scope: Literal["usage:read"] = "usage:read"


def _serialize(row: ApiKey) -> dict[str, Any]:
    return {
        "id": row.id,
        "name": row.name,
        "scope": row.scope,
        "prefix": row.prefix,
        "created_at": iso_utc(row.created_at),
        "last_used_at": iso_utc(row.last_used_at),
        "revoked_at": iso_utc(row.revoked_at),
    }


@router.get("/api-keys")
async def list_api_keys(
    session: Session = Depends(get_session),
    _auth: None = Depends(require_admin_key),
) -> dict[str, Any]:
    """List scoped API keys, newest first. Never includes the secret."""
    return {"api_keys": [_serialize(r) for r in api_keys.list_keys(session)]}


@router.post("/api-keys", status_code=201)
@limiter.limit("10/minute")
async def create_api_key(
    request: Request,
    body: _ApiKeyCreate,
    session: Session = Depends(get_session),
    _auth: None = Depends(require_admin_key),
) -> dict[str, Any]:
    """Create a key. The response's ``key`` is the only time the secret is shown."""
    name = body.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="name must not be blank")
    try:
        row, secret = api_keys.create(session, name=name, scope=body.scope)
    except api_keys.DuplicateKeyNameError:
        raise HTTPException(
            status_code=409, detail="An active API key with this name already exists"
        ) from None
    audit_log.record(
        session,
        request,
        action="api_key.create",
        target_id=str(row.id),
        payload={"name": row.name, "scope": row.scope, "prefix": row.prefix},
    )
    return {**_serialize(row), "key": secret}


@router.delete("/api-keys/{key_id}")
@limiter.limit("10/minute")
async def revoke_api_key(
    request: Request,
    key_id: int,
    session: Session = Depends(get_session),
    _auth: None = Depends(require_admin_key),
) -> dict[str, Any]:
    """Revoke a key. Takes effect on the key's next request; idempotent."""
    already = session.get(ApiKey, key_id)
    was_revoked = already is not None and already.revoked_at is not None
    row = api_keys.revoke(session, key_id)
    if row is None:
        raise HTTPException(status_code=404, detail="API key not found")
    if not was_revoked:
        audit_log.record(
            session,
            request,
            action="api_key.revoke",
            target_id=str(row.id),
            payload={"name": row.name, "prefix": row.prefix},
        )
    return _serialize(row)
