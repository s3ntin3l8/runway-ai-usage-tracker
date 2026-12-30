"""Check a tagged GitHub credential's ``/user`` login before publishing it (#536).

A GitHub file origin names a slot, not an account: the same ``apps.json`` entry, or
the plain ``path:<file>`` origin of a file that is down to one token again, can come
to hold another account's token while an operator tag still names the previous one.
The login the tag was first used with is kept on it; another login moves this
machine's mapping to the account the token really belongs to.
"""

import asyncio
import logging
from typing import Any

from sqlmodel import Session

from app.core.utils import scrub_log
from app.services.account_merge_journal import resolve_merged_account
from app.services.collectors.base import normalize_account_id
from app.services.credentials.sources import is_sidecar_source
from app.services.credentials.tags import CredentialTagRepo
from app.services.source_controls_rev import reserve_source_writes

logger = logging.getLogger(__name__)

PUBLISH, SWITCHED = "publish", "switched"
# Why a result is withheld without the tag moving; both are also the reason shown.
UNPROVEN = "the GitHub login behind the token could not be checked"
STALE = "the token is still filed under its previous account"


def _check(provider_id: str, filed: str, origin: str, sidecar_id: str, login: str | None) -> str:
    from app.core.db import engine

    with Session(engine) as session:
        reserve_source_writes(session)
        tag = CredentialTagRepo.get(
            session, provider_id=provider_id, credential_origin=origin, sidecar_id=sidecar_id
        )
        if tag is None or tag.set_by == "identity_claim":
            return PUBLISH
        if not login:
            return UNPROVEN if tag.verified_subject else PUBLISH

        def resolve(account: str) -> str:
            return resolve_merged_account(session, provider_id, account)

        # The form the collector files accounts under: logins ignore case.
        login = normalize_account_id(login)
        known = tag.verified_subject
        # An automatic tag's account *is* the login it was proved with.
        automatic = tag.set_by in ("identity_verification", "rotation")
        if known is None and automatic and resolve(tag.account_id) != resolve(login):
            known = normalize_account_id(tag.account_id)
        if known is not None and known != login:
            # Scoped to this machine: a deployment-wide tag may still be right elsewhere.
            moved = CredentialTagRepo.set_tag(
                session,
                provider_id=provider_id,
                credential_origin=origin,
                account_id=resolve(login),
                sidecar_id=sidecar_id,
                set_by="identity_verification",
            )
            moved.verified_subject = login
            session.add(moved)
            session.commit()
            return SWITCHED
        if known is None:
            tag.verified_subject = login
            session.add(tag)
            session.commit()
        # Still filed under the previous account (a heartbeat with old hints).
        if filed != "default" and resolve(filed) != resolve(tag.account_id):
            return STALE
        return PUBLISH


async def github_withhold_reason(
    manager: Any, provider_id: str, account_id: str, candidate: dict[str, Any], collector: Any
) -> str | None:
    """Why this poll's result must not be published under ``account_id``, else ``None``."""
    origin = candidate.get("credential_origin")
    sidecar_id = candidate.get("sidecar_id")
    if (
        provider_id != "github"
        or candidate.get("identity_pending")
        or not is_sidecar_source(candidate)
        or not isinstance(origin, str)
        or not isinstance(sidecar_id, str)
    ):
        return None
    login = getattr(collector, "verified_subject", None)
    filed = str(candidate.get("account_slot") or account_id)
    verdict = await asyncio.to_thread(
        _check, provider_id, filed, origin, sidecar_id, login if isinstance(login, str) else None
    )
    if verdict == PUBLISH:
        return None
    reason = verdict
    if verdict == SWITCHED:
        reason = "the token belongs to another GitHub login"
        logger.warning(
            "The GitHub credential %s on %s now belongs to another login: re-tagged it",
            scrub_log(candidate["source_id"]),
            scrub_log(sidecar_id),
        )
    await manager.reconcile_token_cache_from_durable_tags(
        provider_id=provider_id, source_id=candidate["source_id"]
    )
    return reason
