"""Prove which Claude account a credential the server holds belongs to.

A sidecar credential is proven by the collector pinned to its source (see
``claude_verification.verify_collector_cookie`` and
``claude_oauth_verification.collect_native_oauth``). A credential the server holds
itself (pasted in Settings, or set in the server's environment) never went through
that path, so nothing tied it to an account. This module is that proof for it: it
reads the identity from Claude and nothing else. It never touches the database or
the token cache; callers decide what the proof allows.
"""

from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass, field

import httpx

from app.services.account_identity import EMAIL_RE, canonical_account_id
from app.services.billing_type import BillingType
from app.services.collectors.anthropic_console import ConsoleAPIError

OAUTH_PROFILE_URL = "https://api.anthropic.com/api/oauth/profile"

#: How long a successful proof answers for the same credential. The Settings wizard
#: previews a credential while it is typed and saves it moments later: both ask about
#: the same secret, and Claude need not be asked twice. Failures are never cached.
_PROOF_TTL_SECONDS = 300.0
_PROOF_CACHE_MAX = 32


@dataclass(frozen=True)
class ClaudeCredentialProof:
    """The account a credential proved it belongs to."""

    #: The canonical account id: a member's email for claude.ai.
    identity: str
    #: The organization the credential is bound to, when exactly one is usable.
    organization_id: str | None = None
    account_label: str | None = None
    billing_type: BillingType | None = None
    #: The organizations a cookie can read usage from (``{"id", "name"}``). Several of
    #: them and no ``organization_id`` mean the operator chooses one (#1427).
    organizations: tuple[dict[str, str], ...] = field(default_factory=tuple)
    #: Whether every organization Claude listed answered. An incomplete read proves no
    #: binding on its own.
    complete: bool = True

    @property
    def selection_required(self) -> bool:
        return len(self.organizations) > 1 and self.organization_id is None


class ClaudeProofError(Exception):
    """The credential proved nothing. ``status_code`` is what an endpoint should answer.

    422: Claude refused the credential, or it cannot read its own account, so retrying
    the same value never helps. 503: Claude could not be asked; retry later.
    """

    def __init__(self, message: str, status_code: int) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def is_claude_cookie(value: str) -> bool:
    """A claude.ai browser session key (or a Cookie header carrying one)."""
    return value.startswith("sk-ant-sid") or "sessionKey=" in value


def _cache_key(
    provider: str, cookie: str | None, oauth_token: str | None, organization_id: str | None
) -> str:
    """An in-memory index for a credential, never stored. PBKDF2 for the same reason as
    ``account_identity``: CodeQL flags a plain digest of a secret, and one iteration is
    enough for a key that is only compared, never reversed. The chosen organization is
    part of it: a proof without a choice never answers for a save that makes one."""
    material = f"{provider}\0{cookie or ''}\0{oauth_token or ''}\0{organization_id or ''}".encode()
    return hashlib.pbkdf2_hmac("sha256", material, b"runway-claude-proof-cache-v1", 1).hex()


_proof_cache: dict[str, tuple[float, ClaudeCredentialProof]] = {}


def _cached(key: str) -> ClaudeCredentialProof | None:
    entry = _proof_cache.get(key)
    if entry is None:
        return None
    stored_at, proof = entry
    if time.monotonic() - stored_at > _PROOF_TTL_SECONDS:
        _proof_cache.pop(key, None)
        return None
    return proof


def _remember(key: str, proof: ClaudeCredentialProof) -> None:
    if len(_proof_cache) >= _PROOF_CACHE_MAX:
        _proof_cache.pop(min(_proof_cache, key=lambda k: _proof_cache[k][0]), None)
    _proof_cache[key] = (time.monotonic(), proof)


def clear_proof_cache() -> None:
    _proof_cache.clear()


def _console_error(exc: ConsoleAPIError) -> ClaudeProofError:
    if exc.error_type == "auth_failed":
        return ClaudeProofError("Claude rejected this credential: the session has expired", 422)
    if exc.error_type in ("permission_denied", "parse_error", "missing_config"):
        # Refused input (``missing_config``: a value no header may carry, such as one with a
        # line break). No retry of the same value changes the answer.
        return ClaudeProofError(f"Claude did not confirm this credential's account: {exc}", 422)
    return ClaudeProofError(f"{exc}. The credential was not saved; try again.", 503)


async def _prove_cookie(
    client: httpx.AsyncClient, cookie: str, organization_id: str | None = None
) -> ClaudeCredentialProof:
    from app.services.claude_verification import verify_claude_cookie

    try:
        result = await verify_claude_cookie(client, "anthropic", cookie, organization_id)
    except ConsoleAPIError as exc:
        raise _console_error(exc) from exc
    if not result.account_id:
        raise ClaudeProofError("Claude did not confirm this credential's account", 422)
    if organization_id and result.organization_id != organization_id:
        if result.complete:
            raise ClaudeProofError(
                "This Claude session cannot read usage from the chosen organization", 422
            )
        # The chosen organization may only have failed this once.
        raise ClaudeProofError(
            "Claude did not answer for the chosen organization. The credential was not "
            "saved; try again.",
            503,
        )
    return ClaudeCredentialProof(
        identity=canonical_account_id(result.account_id),
        # Several usable organizations leave the binding to the operator; the member's
        # email is still proven, because claude.ai names it whatever the organization.
        organization_id=result.organization_id,
        account_label=result.account_label,
        billing_type=result.billing_type,
        organizations=tuple(result.organizations),
        complete=result.complete,
    )


async def _prove_oauth(client: httpx.AsyncClient, token: str) -> ClaudeCredentialProof:
    from app.services.claude_oauth_usage import billing_model_from_oauth_usage

    headers = {
        "Authorization": f"Bearer {token}",
        "anthropic-beta": "oauth-2025-04-20",
        "User-Agent": "claude-code/2.1.271",
    }
    try:
        response = await client.get(OAUTH_PROFILE_URL, headers=headers, timeout=10)
    except httpx.HTTPError as exc:
        raise ClaudeProofError(
            "Claude connection unavailable. The credential was not saved; try again.", 503
        ) from exc
    if response.status_code == 401:
        raise ClaudeProofError("Claude rejected this OAuth token: it is invalid or expired", 422)
    if response.status_code == 403:
        # A `claude setup-token` token is inference-only: it may call models, but it
        # may not read the account it belongs to or that account's usage.
        raise ClaudeProofError(
            "This OAuth token cannot read its own account (a `claude setup-token` token "
            "is inference-only). Use a claude.ai session cookie instead.",
            422,
        )
    if response.status_code == 429:
        raise ClaudeProofError("Claude rate limited; try again later", 503)
    if response.status_code != 200:
        raise ClaudeProofError(
            f"Claude answered HTTP {response.status_code}. The credential was not saved; "
            "try again.",
            503,
        )
    try:
        profile = response.json()
    except ValueError as exc:
        raise ClaudeProofError("Claude did not confirm this credential's account", 422) from exc
    account = profile.get("account") if isinstance(profile, dict) else None
    email = account.get("email") if isinstance(account, dict) else None
    if not isinstance(email, str) or not EMAIL_RE.fullmatch(email.strip()):
        raise ClaudeProofError("Claude did not confirm this credential's account", 422)
    identity = canonical_account_id(email)
    return ClaudeCredentialProof(
        identity=identity,
        account_label=identity,
        billing_type=await billing_model_from_oauth_usage(client, token),
    )


async def prove_claude_credential(
    *,
    cookie: str | None = None,
    oauth_token: str | None = None,
    organization_id: str | None = None,
    client: httpx.AsyncClient | None = None,
) -> ClaudeCredentialProof:
    """The claude.ai account a cookie and/or an OAuth token belong to.

    When both are given, both must name the same account. ``organization_id`` is the
    organization the operator chose for a cookie that reaches several (#1427): the proof
    binds to it, or fails when the cookie cannot read it. Raises ``ClaudeProofError``
    when nothing was proven.
    """
    from app.services.claude_verification import organization_uuid

    cookie = (cookie or "").strip() or None
    oauth_token = (oauth_token or "").strip() or None
    if not cookie and not oauth_token:
        raise ClaudeProofError("Enter a Claude credential", 422)
    if organization_id:
        if not cookie:
            raise ClaudeProofError(
                "A Claude organization is chosen for a claude.ai session cookie", 422
            )
        try:
            organization_id = organization_uuid(organization_id)
        except ConsoleAPIError as exc:
            raise ClaudeProofError("Choose a Claude organization from the list", 422) from exc
    key = _cache_key("anthropic", cookie, oauth_token, organization_id)
    if (cached := _cached(key)) is not None:
        return cached

    async def prove(http: httpx.AsyncClient) -> ClaudeCredentialProof:
        proofs = []
        if cookie:
            proofs.append(await _prove_cookie(http, cookie, organization_id))
        if oauth_token:
            proofs.append(await _prove_oauth(http, oauth_token))
        if len({p.identity for p in proofs}) > 1:
            raise ClaudeProofError(
                "The session cookie and the OAuth token belong to different Claude accounts",
                422,
            )
        # The cookie proves the organization and the model; the token only the holder.
        return proofs[0]

    if client is not None:
        proof = await prove(client)
    else:
        async with httpx.AsyncClient(follow_redirects=False) as http:
            proof = await prove(http)
    _remember(key, proof)
    return proof
