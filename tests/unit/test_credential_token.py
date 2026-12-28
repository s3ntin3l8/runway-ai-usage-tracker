"""Unit tests for ``app/services/credential_token.py``.

A token is a JSON payload plus its HMAC-SHA256 signature. The tests below
pin the wire format ``issue_credential_token`` writes, which the future
redeem endpoint will rely on.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json

import pytest

from app.services.credential_token import (
    TOKEN_VERSION,
    CredentialTokenError,
    issue_credential_token,
)

SECRET = "test-secret-shared-with-sidecar"


def _fixed_now() -> float:
    """Return a fixed epoch (2026-01-01T00:00:00Z) for deterministic tests."""
    return 1767225600.0


def test_issued_token_carries_signed_claims():
    """The payload holds the claims and the signature covers it."""
    token = issue_credential_token(
        SECRET,
        provider_id="anthropic",
        account_id="alice@example.com",
        ttl_seconds=3600,
        now=_fixed_now(),
    )
    encoded, _, signature = token.rpartition(".")
    payload = base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4))
    assert json.loads(payload) == {
        "v": TOKEN_VERSION,
        "pid": "anthropic",
        "aid": "alice@example.com",
        "exp": _fixed_now() + 3600,
    }
    assert signature == hmac.new(SECRET.encode(), payload, hashlib.sha256).hexdigest()


def test_token_format_is_compact_and_urlsafe():
    """The wire format must be safe to embed in JSON without escaping."""
    token = issue_credential_token(
        SECRET,
        provider_id="anthropic",
        account_id="alice@example.com",
        ttl_seconds=3600,
    )
    # One ``.`` separator (between payload and HMAC). No spaces, no quotes,
    # no JSON-special characters that would force escaping.
    assert token.count(".") == 1
    for ch in token:
        assert ch.isalnum() or ch in "-_."


def test_issue_rejects_non_positive_ttl():
    """TTL of 0 or negative would produce already-expired tokens."""
    with pytest.raises(CredentialTokenError):
        issue_credential_token(SECRET, provider_id="anthropic", account_id="default", ttl_seconds=0)
    with pytest.raises(CredentialTokenError):
        issue_credential_token(
            SECRET, provider_id="anthropic", account_id="default", ttl_seconds=-1
        )


def test_issue_rejects_empty_inputs():
    """Empty provider_id, account_id, or secret is rejected at issue time."""
    with pytest.raises(CredentialTokenError):
        issue_credential_token(SECRET, provider_id="", account_id="default", ttl_seconds=60)
    with pytest.raises(CredentialTokenError):
        issue_credential_token(SECRET, provider_id="anthropic", account_id="", ttl_seconds=60)
    with pytest.raises(CredentialTokenError):
        issue_credential_token("", provider_id="anthropic", account_id="default", ttl_seconds=60)
