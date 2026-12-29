"""Verify the signed identity token from an Authentik forward-auth proxy.

Authentik's outpost sends the user's ID token in ``X-authentik-jwt``, signed with
HS256 and the proxy provider's client secret. The algorithm and the key come from
the configuration only: nothing in the token or in a request header selects them.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass

import jwt

logger = logging.getLogger(__name__)

# Clock tolerance for `exp` (and `iat` / `nbf`, when present).
_LEEWAY_SECONDS = 60
# One line per refusal reason in this window, so a client can't flood the log.
_LOG_INTERVAL_SECONDS = 60.0
_last_logged: dict[str, float] = {}


@dataclass(frozen=True)
class ProxyIdentity:
    """A user a trusted proxy vouches for. ``meta`` goes to the audit log."""

    user: str
    groups: frozenset[str]
    meta: dict[str, str] | None = None


def _log_refusal(reason: str) -> None:
    """*reason* must be a fixed string or an exception class name: it keys the
    throttle, and must never carry the token or a claim."""
    now = time.monotonic()
    last = _last_logged.get(reason)
    if last is not None and now - last < _LOG_INTERVAL_SECONDS:
        return
    _last_logged[reason] = now
    logger.warning("Forward-auth token refused: %s", reason)


def verify_identity_token(
    token: str | None, *, secret: str, issuer: str, audience: str
) -> ProxyIdentity | None:
    """The identity in *token*'s claims, or None when the token is not acceptable."""
    if not token:
        _log_refusal("no token in the request")
        return None
    try:
        claims = jwt.decode(
            token,
            secret,
            algorithms=["HS256"],
            issuer=issuer,
            audience=audience,
            leeway=_LEEWAY_SECONDS,
            options={"require": ["exp", "iss", "aud"]},
        )
    except Exception as exc:  # fail closed, whatever a malformed token raises
        # The class name only: messages can quote the token's contents.
        _log_refusal(type(exc).__name__)
        return None

    user = claims.get("preferred_username")
    if not isinstance(user, str) or not user:
        _log_refusal("no preferred_username claim")
        return None
    meta: dict[str, str] = {}
    email = claims.get("email")
    if isinstance(email, str) and email:
        meta["email"] = email
    raw_groups = claims.get("groups")
    groups = (
        [g for g in raw_groups if isinstance(g, str) and g] if isinstance(raw_groups, list) else []
    )
    if groups:
        # "|" matches how Authentik delimits its plain groups header.
        meta["groups"] = "|".join(groups)
    return ProxyIdentity(user=user, groups=frozenset(groups), meta=meta or None)
