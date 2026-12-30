"""Collect a claude.ai session the server holds in its own environment (#724).

``CLAUDE_SESSION_TOKEN`` names a claude.ai session key the operator gave the server
directly, without a sidecar. The collectors only read the token cache, and nothing put
this credential there, so it was listed but never collected, and never became an account.

The session is proven the way a pasted one is (``claude_credential_proof``): Claude names
the member behind it, that account is created or bound, and the session joins it as one
more source. The proof runs in the background, never inside a collector sync: a sync only
starts it, and the proof re-syncs the collectors once it has an answer.

``CLAUDE_CODE_OAUTH_TOKEN`` is not collected. A ``claude setup-token`` token is
inference-only: Claude refuses it both the account profile and the usage it would need
(HTTP 403), so it can neither name its account nor publish a card.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import time
from dataclasses import dataclass
from enum import Enum
from typing import Any

from app.services.token_cache import token_cache

logger = logging.getLogger(__name__)

PROVIDER_ID = "anthropic"
ENV_VARIABLE = "CLAUDE_SESSION_TOKEN"
#: First retry after a failed proof, doubled per failure up to the cap.
RETRY_BASE_SECONDS = 300.0
RETRY_CAP_SECONDS = 6 * 3600.0


def env_source_id() -> str:
    from app.services.credentials.sources import server_source_id

    return server_source_id(PROVIDER_ID, "env", ENV_VARIABLE)


@dataclass
class _EnvProofState:
    fingerprint: str | None = None
    identity: str | None = None
    failures: int = 0
    retry_at: float = 0.0
    task: asyncio.Task[None] | None = None


_state = _EnvProofState()


def reset_state() -> None:
    global _state
    if _state.task is not None and not _state.task.done():
        _state.task.cancel()
    _state = _EnvProofState()


def env_session_cookie() -> str | None:
    value = (os.getenv(ENV_VARIABLE) or "").strip()
    return value or None


def _fingerprint(cookie: str) -> str:
    # Compared in memory only. PBKDF2 rather than a plain digest of a secret, as in
    # ``account_identity`` (CodeQL), one iteration: nothing is ever stored or reversed.
    return hashlib.pbkdf2_hmac("sha256", cookie.encode(), b"runway-claude-env-session-v1", 1).hex()


def _tokens(cookie: str) -> dict[str, str]:
    return {
        "session_cookie": cookie,
        "cookie_session": cookie,
        "cookie_sessionKey": cookie,
    }


def _source_metadata() -> dict[str, Any]:
    return {"source_type": "env", "source_label": ENV_VARIABLE}


async def sync_env_source(manager: Any) -> None:
    """Keep the proven environment session cached, or start proving it. Never blocks.

    Called on every collector sync. A proven session is re-cached (the cache is in memory
    and outlives no restart); an unproven one starts a background proof unless one is
    running or the last failure has not yet earned a retry.
    """
    cookie = env_session_cookie()
    if cookie is None:
        if _state.fingerprint is not None:
            reset_state()
        return
    fingerprint = _fingerprint(cookie)
    if _state.fingerprint != fingerprint:
        # A different session (only a restart changes the environment, but tests and
        # a reloaded process do): nothing proven about the old one applies.
        reset_state()
        _state.fingerprint = fingerprint
    if _state.identity is not None:
        # The account the session is filed under is the database's to say, not this
        # process's memory: a merge moves the source row to the surviving account, and
        # the retired id must never get the bundle back.
        filed = await asyncio.to_thread(_filed_account)
        if filed is _Filed.MERGED_AWAY:
            return
        if filed is None:
            # The row is gone (the credential was forgotten): prove the session again.
            _state.identity = None
        else:
            _state.identity = filed
            await token_cache.store(
                PROVIDER_ID,
                _tokens(cookie),
                account_id=filed,
                source_id=env_source_id(),
                source_metadata=_source_metadata(),
            )
            return
    if _state.task is not None and not _state.task.done():
        return
    if time.monotonic() < _state.retry_at:
        return
    _state.task = asyncio.create_task(_prove_and_attach(manager, cookie, fingerprint))


async def _prove_and_attach(manager: Any, cookie: str, fingerprint: str) -> None:
    from app.services.claude_credential_proof import ClaudeProofError, prove_claude_credential

    try:
        proof = await prove_claude_credential(cookie=cookie)
    except ClaudeProofError as exc:
        await asyncio.to_thread(
            _record_failure, "auth_failed" if exc.status_code == 422 else "unavailable", None
        )
        _state.failures += 1
        delay = min(RETRY_BASE_SECONDS * 2 ** (_state.failures - 1), RETRY_CAP_SECONDS)
        _state.retry_at = time.monotonic() + delay
        logger.warning(
            "%s could not be proven (%s); retrying in %d minutes",
            ENV_VARIABLE,
            exc.message,
            int(delay // 60),
        )
        return
    except Exception:
        _state.failures += 1
        _state.retry_at = time.monotonic() + RETRY_BASE_SECONDS
        logger.warning("%s proof failed unexpectedly", ENV_VARIABLE, exc_info=True)
        return
    if _state.fingerprint != fingerprint:
        return  # the session changed while it was being proven
    account, accepted = await asyncio.to_thread(_bind_and_register, proof)
    if not accepted:
        # The account is disabled, archived, or follows another organization: the
        # operator decided that, and a proof does not overrule them. Say so on the
        # source row, and ask again later.
        await asyncio.to_thread(
            _record_failure,
            "unavailable",
            f"{account} does not accept this session: the account is disabled, "
            "archived, or follows another Claude organization",
        )
        _state.retry_at = time.monotonic() + RETRY_CAP_SECONDS
        logger.warning(
            "%s belongs to an account that does not accept it (disabled, archived, or "
            "bound to another organization); not collecting it",
            ENV_VARIABLE,
        )
        return
    _state.identity = account
    _state.failures = 0
    await token_cache.store(
        PROVIDER_ID,
        _tokens(cookie),
        account_id=account,
        source_id=env_source_id(),
        source_metadata=_source_metadata(),
    )
    await manager.sync_collectors(force=True)


class _Filed(Enum):
    MERGED_AWAY = "merged_away"


def _filed_account() -> str | _Filed | None:
    """The account the session's source row is filed under, ``None`` when there is none,
    or ``_Filed.MERGED_AWAY`` when that account no longer exists."""
    from sqlmodel import Session

    from app.core.db import engine
    from app.services.account_merges import is_merged_away
    from app.services.credentials.sources import resolve_source_account

    with Session(engine) as session:
        account = resolve_source_account(session, PROVIDER_ID, env_source_id())
        if account is None or account == "default":
            return None
        if is_merged_away(session, PROVIDER_ID, account):
            return _Filed.MERGED_AWAY
        return account


def env_session_cookie_for(account_id: str) -> str | None:
    """The environment session, when it is filed under ``account_id``; else ``None``.

    The account's organization choice (#1427) is proven against the session it collects
    from, and the environment session is that only for the account it was filed under.
    """
    cookie = env_session_cookie()
    if cookie is None or _filed_account() != account_id:
        return None
    return cookie


def _bind_and_register(proof: Any) -> tuple[str, bool]:
    """Create or bind the proven account and file the session under it. One transaction.

    Returns the account the session belongs to (after any merge) and whether that account
    took it. A proven identity that was merged away is never re-created: the session follows
    the merge to the account it went into, as every other write path does.
    """
    from sqlmodel import Session

    from app.core.db import engine
    from app.services.account_merges import is_merged_away
    from app.services.collector_claude_identity import bind_claude_account
    from app.services.credentials.sources import register_server_source

    with Session(engine) as session:
        account = is_merged_away(session, PROVIDER_ID, proof.identity) or proof.identity
        if not bind_claude_account(
            session,
            PROVIDER_ID,
            account,
            proof.organization_id,
            account_label=proof.account_label,
            billing_type=proof.billing_type,
        ):
            return account, False
        register_server_source(
            session,
            provider_id=PROVIDER_ID,
            account_id=account,
            source_type="env",
            label=ENV_VARIABLE,
            token_types=["session_cookie"],
        )
        session.commit()
    return account, True


def _record_failure(health: str, detail: str | None) -> None:
    """Show why the session is not collected on its row (the credential views read it)."""
    from sqlmodel import Session

    from app.core.db import engine
    from app.services.credentials.sources import (
        record_source_result,
        register_server_source,
    )

    try:
        with Session(engine) as session:
            row = register_server_source(
                session,
                provider_id=PROVIDER_ID,
                account_id="default",
                source_type="env",
                label=ENV_VARIABLE,
                token_types=["session_cookie"],
            )
            record_source_result(row, health)
            if detail:
                row.last_error = detail
            session.add(row)
            session.commit()
    except Exception:
        logger.warning("Could not record the %s proof failure", ENV_VARIABLE, exc_info=True)
