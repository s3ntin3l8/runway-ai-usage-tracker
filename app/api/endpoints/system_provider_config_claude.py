"""Claude credential-proof helpers for the provider-config endpoints.

Moved verbatim out of system_provider_config.
"""

import asyncio
from typing import Any
from uuid import UUID

from fastapi import HTTPException
from sqlmodel import Session, select

from app.api.endpoints.system_provider_config_apply import row_exists as _row_exists
from app.api.endpoints.system_provider_config_models import (
    ProviderConfigUpdate as _ProviderConfigUpdate,
)
from app.models.db import (
    ProviderConfig,
)
from app.services.account_identity import (
    EMAIL_RE,
    HASH_RE,
)
from app.services.claude_credential_proof import ClaudeCredentialProof


def _provable_claude_account(provider_id: str, account_id: str) -> bool:
    """Whether a credential's proof can name this account: an email, or an organization."""
    if provider_id == "anthropic_console":
        try:
            return str(UUID(account_id)) == account_id
        except ValueError:
            return False
    return bool(EMAIL_RE.match(account_id))


async def _prove_pasted_claude_credential(
    session: Session, account_id: str, body: _ProviderConfigUpdate
) -> ClaudeCredentialProof | None:
    """Prove the Claude credential this write stores, or ``None`` when it stores none.

    Only a new value is proven: a label, billing or archive edit, a clear, or a resend of
    the value already stored asks Claude nothing.
    """
    from app.services.claude_credential_proof import (
        ClaudeProofError,
        is_claude_cookie,
        prove_claude_credential,
    )

    row = await asyncio.to_thread(
        lambda: session.exec(
            select(ProviderConfig).where(
                ProviderConfig.provider_id == "anthropic",
                ProviderConfig.account_id == account_id,
            )
        ).first()
    )
    cookie: str | None = None
    oauth_token: str | None = None
    if body.api_key and not body.clear_api_key:
        key = _normalize_pasted_api_key(body.api_key)
        if key and (row is None or key != row.api_key):
            if is_claude_cookie(key):
                cookie = key
            else:
                oauth_token = key
    if body.session_cookie and not body.clear_session_cookie:
        pasted = _stored_claude_session_cookie(body.session_cookie)
        if pasted and (row is None or pasted != row.session_cookie):
            if cookie and cookie != pasted:
                raise HTTPException(
                    status_code=422, detail="Enter the Claude session cookie in one field only"
                )
            cookie = pasted
    if not cookie and not oauth_token:
        if not body.organization_id:
            return None
        # Only an organization is chosen (#1427): it is proven against the session the
        # account already collects from, which must still be this account's.
        if row is None:
            raise HTTPException(status_code=404, detail="Claude account not found")
        cookie = await _held_claude_session_cookie(row)
        if cookie is None:
            raise HTTPException(
                status_code=422,
                detail="This account holds no claude.ai session to choose an organization for",
            )
    try:
        proof = await prove_claude_credential(
            cookie=cookie, oauth_token=oauth_token, organization_id=body.organization_id
        )
    except ClaudeProofError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    if row is not None and body.organization_id and proof.identity != account_id:
        raise HTTPException(
            status_code=409,
            detail=f"This account's session now belongs to {proof.identity}, not {account_id}.",
        )
    return proof


def _claude_organization_state(proof: ClaudeCredentialProof) -> dict[str, Any]:
    """The organizations a claude.ai session reaches, and whether one must be chosen."""
    return {
        "organizations": list(proof.organizations),
        "organization_id": proof.organization_id,
        "organization_required": proof.selection_required,
    }


async def _held_claude_session_cookie(row: ProviderConfig) -> str | None:
    """The claude.ai session a saved account collects from on the server, if any.

    A cookie pasted in Settings first; else the server's own ``CLAUDE_SESSION_TOKEN``,
    when that session is filed under this account. A sidecar's session is not the
    server's to prove: its organization is chosen in Fleet.
    """
    from app.services.claude_credential_proof import is_claude_cookie
    from app.services.claude_server_sources import env_session_cookie_for

    if row.session_cookie:
        return row.session_cookie
    if row.api_key and is_claude_cookie(row.api_key):
        return row.api_key
    return await asyncio.to_thread(env_session_cookie_for, row.account_id)


def _claude_account_for_proof(
    session: Session, account_id: str, proof: ClaudeCredentialProof
) -> str:
    """The account a proven Claude credential saves onto, or a 409 when it may not.

    A new account takes the proven identity: a ``default`` or hash placeholder is only a
    name the wizard suggested before the proof. An existing account keeps its id, so a
    credential that proves another account never lands on it. An account kept under a
    placeholder from before identities were proven is not re-keyed here; moving its
    history is a merge, which the operator runs.
    """
    if account_id == proof.identity:
        _refuse_another_organization(session, account_id, proof)
        return account_id
    placeholder = account_id == "default" or bool(HASH_RE.match(account_id))
    if _row_exists(session, "anthropic", account_id):
        if placeholder:
            detail = (
                f"This credential belongs to {proof.identity}. This account predates verified "
                f"Claude identities: add the credential as {proof.identity} and merge this "
                "account into it."
            )
        else:
            detail = f"This credential belongs to {proof.identity}, not {account_id}."
        raise HTTPException(status_code=409, detail=detail)
    if placeholder:
        _refuse_another_organization(session, proof.identity, proof)
        return proof.identity
    raise HTTPException(
        status_code=409, detail=f"This credential belongs to {proof.identity}, not {account_id}."
    )


def _refuse_another_organization(
    session: Session, account_id: str, proof: ClaudeCredentialProof
) -> None:
    """A 409 when the cookie proved another organization than the one the account follows.

    The collectors read only the account's own organization, so a credential bound to a
    different one would be saved and then never collected. A cookie with several usable
    organizations proves none of them, and is accepted.
    """
    if proof.organization_id is None:
        return
    row = session.exec(
        select(ProviderConfig).where(
            ProviderConfig.provider_id == "anthropic",
            ProviderConfig.account_id == account_id,
        )
    ).first()
    if row is not None and row.claude_organization_id not in (None, proof.organization_id):
        raise HTTPException(
            status_code=409,
            detail=(
                f"This credential belongs to {proof.identity} in another Claude organization "
                "than the one this account follows."
            ),
        )


def _bind_proven_claude_organization(
    session: Session, provider_id: str, account_id: str, organization_id: str
) -> None:
    """Remember the organization a pasted cookie proved, unless the account has one.

    An account bound to another organization never gets here: the save was refused
    before anything was written (``_refuse_another_organization``).
    """
    row = session.exec(
        select(ProviderConfig).where(
            ProviderConfig.provider_id == provider_id,
            ProviderConfig.account_id == account_id,
        )
    ).first()
    if row is not None and row.claude_organization_id is None:
        row.claude_organization_id = organization_id
        session.add(row)
        session.commit()


def _normalize_pasted_api_key(val: str) -> str:
    """The value a pasted API key is stored as: a bare bearer token or session key."""
    if not val:
        return val
    if val.lower().startswith("bearer "):
        return val[7:].strip()
    if "sessionKey=" in val:
        # Only truncate if it's NOT a full multi-cookie header.
        if not ("cf_clearance" in val or "__cf_bm" in val or val.count(";") > 2):
            for part in val.split(";"):
                part = part.strip()
                if part.startswith("sessionKey="):
                    return part[11:].strip()
        return val
    if "__Secure-next-auth.session-token=" in val:
        for part in val.split(";"):
            part = part.strip()
            if part.startswith("__Secure-next-auth.session-token="):
                return part[32:].strip()
    return val


def _normalize_claude_session_cookie(val: str) -> str | None:
    """The bare ``sessionKey`` of a short pasted Cookie header, or ``None`` to keep it all.

    A full multi-cookie header (Cloudflare's ``cf_clearance`` among them) is stored whole,
    because claude.ai needs every cookie in it.
    """
    if "cf_clearance" in val or "__cf_bm" in val or val.count(";") > 2:
        return None
    for part in val.split(";"):
        part = part.strip()
        if part.startswith("sessionKey="):
            return part[11:].strip()
    return None


def _stored_claude_session_cookie(val: str) -> str:
    """The value a pasted claude.ai session cookie is stored as."""
    if val and (";" in val or "=" in val):
        return _normalize_claude_session_cookie(val) or val
    return val


# Public names for the module-boundary rule. The facade re-exports the private names.
bind_proven_claude_organization = _bind_proven_claude_organization
claude_account_for_proof = _claude_account_for_proof
claude_organization_state = _claude_organization_state
held_claude_session_cookie = _held_claude_session_cookie
normalize_claude_session_cookie = _normalize_claude_session_cookie
normalize_pasted_api_key = _normalize_pasted_api_key
provable_claude_account = _provable_claude_account
prove_pasted_claude_credential = _prove_pasted_claude_credential
refuse_another_organization = _refuse_another_organization
stored_claude_session_cookie = _stored_claude_session_cookie
