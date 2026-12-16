"""Source identity, merge, and borrowing helpers for the token cache.

Split from ``token_cache`` so persistence and read orchestration can change
independently. No cache key or TTL behavior lives here.
"""

import logging
import math
import time
from contextvars import ContextVar
from typing import Any

from app.core.utils import CREDENTIAL_VALUE_KEYS, IdentityExtractor, scrub_log
from app.services.account_identity import canonical_account_id

logger = logging.getLogger(__name__)

active_source: ContextVar[tuple[str, str, str] | None] = ContextVar(
    "active_credential_source", default=None
)

OAUTH_CREDENTIAL_KEYS = {
    "oauth_token",
    "refresh_token",
    "id_token",
    "access_token",
    "cli_access_token",
    "cli_expires_at",
    "cli_device_id",
    "expiry_date",
    "client_id",
    "oauth_account_uuid",
    "oauth_read_only",
    "xai_access",
    "xai_refresh",
}
CLI_FAMILY_KEYS = frozenset({"cli_access_token", "cli_expires_at", "cli_device_id"})


def credential_expiry(tokens: dict[str, str]) -> float | None:
    expiry = IdentityExtractor.exp_from_tokens(tokens)
    if expiry is not None or not tokens.get("cli_access_token"):
        return expiry
    try:
        cli_expiry = float(tokens["cli_expires_at"])
        # Non-finite expiry stays unknown, preserving the replacement recovery path.
        return cli_expiry if math.isfinite(cli_expiry) else None
    except (KeyError, ValueError, TypeError):
        return None


def is_staler(incoming: dict[str, str], existing: dict[str, str]) -> bool:
    """True when *incoming* should not be allowed to replace *existing*.

    A spent incoming access token is maximally stale only while the cached
    side still has life — or carries no expiry to compare against (e.g. an
    unpatched binary, or a provider whose existing entry predates an
    expiry-stamping fix). Without that second clause `exist_exp is None`
    would make the two sides incomparable and the expired push would win
    on recency alone (this is exactly how one sidecar's expired
    Antigravity token clobbered another's valid one).

    When BOTH sides are already spent, the newer lineage wins instead of
    the incoming one being rejected out of hand. That is what lets a
    machine that has just rotated its refresh token deliver it on its next
    push: between CLI rotations every access JWT it reports is expired, so
    an unconditional "expired means maximally stale" rule would pin a dead
    refresh token in the cache forever (issue #474).

    Otherwise only meaningful when BOTH carry a comparable expiry
    (`exp_from_tokens` — JWT `exp` or `expiry_date`). Opaque credentials
    (api keys, cookies) yield None on either side, so this returns False
    and the normal overwrite wins.
    """
    now = time.time()
    inc_exp = credential_expiry(incoming)
    exist_exp = credential_expiry(existing)
    if inc_exp is not None and inc_exp < now:
        if exist_exp is None or exist_exp >= now:
            return True
        # Both lineages are spent — fall through and compare them.
    if inc_exp is None or exist_exp is None:
        return False
    return inc_exp < exist_exp


def merge_cli_family(
    target: dict[str, str], incoming: dict[str, str], *, prefer_incoming: bool
) -> None:
    """The device identity and expiry belong to the selected CLI bearer."""
    if incoming.get("cli_access_token") and prefer_incoming:
        for key in CLI_FAMILY_KEYS:
            target.pop(key, None)
        target.update({key: value for key, value in incoming.items() if key in CLI_FAMILY_KEYS})


AUTH_VALUE_KEYS = CREDENTIAL_VALUE_KEYS
OAUTH_TOKEN_VALUE_KEYS = AUTH_VALUE_KEYS - {"api_key", "session_cookie"}

# Origins the user typed into the dashboard. They outrank every other origin
# (sidecar ids, "server") when a later push re-stamps `source`: a sidecar
# pushing *any* credential for the same account must not reclassify an
# explicit paste, or collectors read `input_source=sidecar` for the pasted
# key and a 401 on it stops being treated as authoritative (PR #352 review).
_EXPLICIT_SOURCES = frozenset({"config", "manual_config"})


def resolve_source(incoming: str | None, existing: str | None) -> str | None:
    """Pick the winning origin for an entry being (re)stored.

    Falsy incoming keeps the previous origin; an explicit dashboard origin is
    never downgraded by a sidecar/server push; otherwise the later push wins.
    """
    if not incoming:
        return existing
    if not existing:
        return incoming
    if existing in _EXPLICIT_SOURCES and incoming not in _EXPLICIT_SOURCES:
        return existing
    return incoming


class SourceCacheInstance:
    """An opaque, process-local identity retaining one live cache entry."""

    __slots__ = ("_entry",)

    def __init__(self, entry: object):
        self._entry = entry

    def __eq__(self, other: object) -> bool:
        return isinstance(other, SourceCacheInstance) and self._entry is other._entry

    def __hash__(self) -> int:
        return id(self._entry)

    def __repr__(self) -> str:
        return "<SourceCacheInstance>"


def is_foreign_account_entry(entry_account_id: str, wanted_account_id: str | None) -> bool:
    """True when a cache entry is keyed to a *different, identified* account.

    Identity-mismatch fallbacks (a collector searching every cached entry
    for a usable token) may only borrow entries that carry no identity of
    their own — ``"default"`` or an opaque credential hash — or the wanted
    account itself. An entry keyed by another email belongs to that
    account; using it would report account B's quota on account A's card.
    """
    entry = canonical_account_id(entry_account_id)
    if wanted_account_id and entry == canonical_account_id(wanted_account_id):
        return False
    return "@" in entry


def borrowable_entries(
    entries: list[dict[str, Any]], wanted_account_id: str | None, *, provider: str = ""
) -> list[dict[str, Any]]:
    """Filter ``get_accounts`` rows down to those a fallback may borrow.

    Drops entries keyed to another identified account
    (:func:`is_foreign_account_entry`). One exception keeps the identity
    bootstrap working: an *unpinned* collector (``wanted_account_id`` is
    None, e.g. a fresh server with no ``LatestUsage`` row yet) may borrow
    when the cache holds exactly one identified account — a single-account
    deployment has no cross-account risk, and that first card is what pins
    the collector to its identity. When everything is excluded the outage
    is logged instead of going silent.
    """
    allowed = [
        a for a in entries if not is_foreign_account_entry(a["account_id"], wanted_account_id)
    ]
    if allowed or not entries:
        return allowed
    identities = {canonical_account_id(a["account_id"]) for a in entries}
    if not wanted_account_id and len(identities) == 1:
        return entries
    logger.warning(
        "%s: %d cached credential(s) belong to other accounts; not borrowing any for %s",
        scrub_log(provider or "token_cache"),
        len(entries),
        "the unpinned collector" if not wanted_account_id else "this account",
    )
    return []
