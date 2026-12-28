"""Short-lived server-issued credential tokens for sidecar redemption.

The sidecar learns about ``provider_configs`` rows via the public
``/fleet/config`` endpoint (no secrets on the wire). For each
``(provider_id, account_id)`` row, ``/fleet/config`` embeds a signed
``credential_token`` that the sidecar redeems via
``POST /api/v1/fleet/credentials/redeem`` to fetch the actual decrypted
credentials (api_key, session_cookie, oai_sc_cookie).

Token format (``base64url`` of):

  ``"<json_payload>.<hex_hmac>"``

The HMAC is computed over the JSON payload using the server's
``INGEST_API_KEY`` — the same secret the sidecar uses for the ingest
endpoint — so a compromised token alone (without the HMAC secret) is
useless, and a leaked HMAC secret without a token is also useless.
Both layers are required at the redeem endpoint.

Tokens are time-limited (TTL configurable via ``CREDENTIAL_TOKEN_TTL_SECONDS``
on the server). The sidecar is expected to refetch them on its normal
heartbeat cadence; a stolen token has a short blast radius.

The module is the stdlib-only ``app/`` half of the pair. The matching
half in ``scripts/sidecar_pkg/credentials.py`` decodes and verifies the
same token format on the sidecar (the sidecar only needs to *issue*
equivalent tokens to itself for cache identity pinning; it doesn't
verify server-issued tokens — those are opaque references redeemed via
the server endpoint).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from typing import Any

# Bumped when the token format changes in a backwards-incompatible way.
# The redeem endpoint refuses tokens that don't carry the current version,
# forcing a re-issue when the format changes.
TOKEN_VERSION = 1


class CredentialTokenError(ValueError):
    """Raised when a credential token is malformed, expired, or unverifiable."""


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def issue_credential_token(
    secret: str,
    *,
    provider_id: str,
    account_id: str,
    ttl_seconds: int,
    now: float | None = None,
) -> str:
    """Issue a signed token scoped to ``(provider_id, account_id)``.

    Args:
        secret: HMAC secret. Must match what the redeem endpoint uses for
            verification (in practice, the server's ``INGEST_API_KEY``).
        provider_id: Provider the token redeems credentials for.
        account_id: Account within ``provider_id`` the token redeems.
        ttl_seconds: Time-to-live for the token. ``0`` or negative values
            raise ``CredentialTokenError`` (use a non-zero TTL in
            practice; tests may opt into short windows).
        now: Override the current time (epoch seconds). Tests use this to
            generate tokens deterministically.

    Returns:
        The compact ``base64url(json_payload).hex_hmac`` string.

    Raises:
        CredentialTokenError: When ``ttl_seconds`` is non-positive or the
            inputs are otherwise unsuitable for encoding.
    """
    if ttl_seconds <= 0:
        raise CredentialTokenError(f"ttl_seconds must be positive, got {ttl_seconds}")
    if not provider_id or not account_id:
        raise CredentialTokenError("provider_id and account_id are required and must be non-empty")
    if not secret:
        raise CredentialTokenError("HMAC secret is required")

    ts = now if now is not None else time.time()
    payload: dict[str, Any] = {
        "v": TOKEN_VERSION,
        "pid": provider_id,
        "aid": account_id,
        "exp": int(ts + ttl_seconds),
    }
    payload_bytes = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    signature = hmac.new(secret.encode("utf-8"), payload_bytes, hashlib.sha256).hexdigest()
    encoded_payload = _b64url_encode(payload_bytes)
    return f"{encoded_payload}.{signature}"
