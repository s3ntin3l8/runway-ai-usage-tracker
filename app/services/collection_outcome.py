# app/services/collection_outcome.py
"""What one collector's run says about its account, for the card write path."""

import asyncio
import logging
from typing import Any

from app.core.utils import scrub_log
from app.services.collector_failover import is_verifier_key

logger = logging.getLogger(__name__)


def collection_outcome(key: str, smart: Any, res: Any) -> dict[str, Any] | None:
    """The outcome of collector *key*, or None when it has no server account to record.

    *res* is the collector's cards, or the exception (``CancelledError`` for a timeout)
    that ended its run.
    """
    provider_id = getattr(getattr(smart, "collector", None), "PROVIDER_ID", None)
    account_id = getattr(getattr(smart, "collector", None), "account_id", None) or "default"
    failed = isinstance(res, (Exception, asyncio.CancelledError))
    state = "failed" if failed else (smart.last_collection_state if smart else "failed")
    # A pending verifier has no proven account identity yet. Its failure must not be
    # attributed to the shared server:<provider> contribution under `default` (which may
    # belong to another credential or an archived account). And it is not the server's own
    # credential: once it has adopted a proven email its state must not be recorded against
    # that account's server outcome.
    if is_verifier_key(key):
        if account_id == "default" and failed:
            logger.debug(
                "Identity-pending collection failed for %s; no account outcome recorded",
                scrub_log(provider_id),
            )
        return None
    return {
        "provider_id": provider_id,
        "account_id": account_id,
        # The *contribution* source ("the server collected this card"), which
        # LatestUsageContribution/accumulator key on. Not a credential id: which
        # credential answered is stamped on its CredentialSource row
        # (last_success_at / is_active), see ``_record_source_health``.
        "source_id": f"server:{provider_id}",
        "state": state,
        # The accounts the cards name, which can differ from the collector's.
        "card_accounts": sorted({str(c.get("account_id")) for c in res if c.get("account_id")})
        if isinstance(res, list)
        else [],
        # Why a failed/skipped source goes stale; shown on the card.
        "reason": (
            "collection timed out"
            if isinstance(res, asyncio.CancelledError)
            else f"collection raised {type(res).__name__}"
            if failed
            else (smart.last_collection_reason if smart else "")
        ),
    }
