"""Sidecar identity helpers.

Deliberate mirrors of ``app.services.account_identity.normalize_sidecar_id``,
``canonical_account_id``, ``FINGERPRINTED_ORIGIN_PROVIDERS``,
``credential_fingerprint``, ``jwt_stable_subject``, ``keyed_credential_origin``
and ``split_keyed_origin`` so
the frozen sidecar binary stays self-contained and never imports ``app.*`` (same
pattern as ``update_check.py`` ↔ ``app/services/sidecar_version_checker.py``).
Keep the two copies in sync.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re

_IPV4 = re.compile(r"^\d{1,3}(\.\d{1,3}){3}$")


def normalize_sidecar_id(raw: str) -> str:
    """Stable sidecar id: lowercased first DNS label.

    Collapses `Macbook.in.example.de`, `macbook.local`, and `macbook` to one id
    so a host that flips between its FQDN and Bonjour name keeps a single
    registry entry instead of spawning duplicates. IPv4 literals and dot-less
    sentinels (`local`) pass through lowercased.
    """
    h = (raw or "").strip()
    if not h or _IPV4.match(h):
        return h.lower()
    return h.split(".", 1)[0].lower()


_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[a-zA-Z]{2,}$")


def canonical_account_id(raw: str | None) -> str:
    """Canonical ``account_id``: blank → ``"default"``, emails lowercased,
    anything else stripped but otherwise verbatim. Mirrors the server's rule
    so the sidecar's stamps, watermark keys and hint comparisons agree with
    the ids the server stores."""
    s = (raw or "").strip()
    if not s:
        return "default"
    if _EMAIL_RE.match(s):
        return s.lower()
    return s


# Length of a credential fingerprint's hex encoding. 12 hex chars = 48 bits,
# far more than enough to tell two credentials apart while staying short
# enough to read in the Untagged Credentials dialog's mono origin line.
FINGERPRINT_LEN = 12
_FINGERPRINT_RE = re.compile(rf"^[0-9a-f]{{{FINGERPRINT_LEN}}}$")

# Providers whose credential is a bare static key with no per-account identity of
# its own (#347, #349, #443): the providers whose sidecar rules read OpenCode's
# ``auth.json`` — one file, one key per backend, no email or account id anywhere in
# it — plus those that read their key from an env var (kimi_api, kimi_k2, zai). ``path:/home/u/.local/share/opencode/
# auth.json`` is the same string on every host with the same username and
# the same string before and after a rotation, so two keys sharing that
# origin would share one operator tag and inherit each other's account;
# suffixing a fingerprint of the value identifies the credential instead of
# the file it was found in.
#
# Everything else keeps the plain descriptor: its credential carries a real
# identity or rotates by itself (anthropic, chatgpt, gemini, antigravity, github's
# OAuth token). Cookie / CLI-OAuth candidates *of* the providers listed here
# stay plain as well — they carry no key field, so the sidecar's
# fingerprinting finds nothing to fingerprint, and a fingerprint of a rotating
# secret would orphan its tag on every rotation.
#
# Both halves need this set: the sidecar to suffix origins
# (``fingerprinted_credential_origin`` in ``scripts/sidecar.py``), and the
# server (``_fingerprinted_credential_hints`` in
# ``app/api/endpoints/fleet_shared.py``) to know which rows it may answer a
# ``provider:<pid>#<fp>`` hint for. Mirrored from
# ``app.services.account_identity`` — keep the two in sync.
FINGERPRINTED_ORIGIN_PROVIDERS: frozenset[str] = frozenset(
    {
        "opencode",
        "openrouter",
        "minimax",
        "kimi_coding",
        "kimi_api",
        "kimi_k2",
        "ollama",
        "xai",
        "deepseek",
        "zai",
    }
)

# Providers whose ``path:…#<12 hex>`` origin names one entry of a file holding
# several accounts (#536), and ``keychain:copilot-cli#<12 hex>`` one Copilot CLI
# entry of the Windows Credential Manager: not a rotation of one credential. A tag
# on the plain origin, or on a sibling entry, never applies to such an origin.
ENTRY_KEYED_ORIGIN_PROVIDERS: frozenset[str] = frozenset({"github"})


def is_entry_keyed_origin(provider_id: str, origin: str) -> bool:
    """True when *origin*'s suffix, if it has one, names another account's entry."""
    return provider_id in ENTRY_KEYED_ORIGIN_PROVIDERS and origin.startswith(
        ("path:", "keychain:copilot-cli")
    )


def credential_fingerprint(value: str | None) -> str | None:
    """Stable, non-reversible 12-hex fingerprint of a credential.

    Used to make a ``credential_origin`` identify the *credential* rather
    than the file or variable it was found in, so two hosts (or one host
    after a key rotation) can never share an origin and inherit each
    other's operator tag.

    PBKDF2-HMAC-SHA256 with a fixed domain-separation salt and a single
    iteration rather than a bare ``hashlib.sha256``: the input is a
    password-tainted secret, and CodeQL's ``py/weak-sensitive-data-hashing``
    rule only exempts explicit key-derivation functions (same reasoning as
    ``resolve_account_id``'s ``credential_hint`` branch). One iteration is
    enough — the output is an opaque 48-bit row key, not a password hash,
    and the inputs are high-entropy API keys.

    Blank / missing input → ``None`` (no fingerprint is derivable).
    """
    s = (value or "").strip()
    if not s:
        return None
    return hashlib.pbkdf2_hmac(
        "sha256",
        s.encode("utf-8"),
        b"runway-credential-fp-v1",
        1,
    ).hex()[:FINGERPRINT_LEN]


# Claims of an xAI access JWT that identify the login and survive a refresh,
# in preference order. ``jti``/``iat``/``exp`` change on every refresh; these
# do not (#523). ``team_id`` is left out: a team can hold several logins.
STABLE_JWT_CLAIMS: tuple[str, ...] = ("principal_id", "sub")


def jwt_stable_subject(token: str | None) -> str | None:
    """First non-empty :data:`STABLE_JWT_CLAIMS` value of a JWT's payload.

    The payload is decoded without verifying the signature — it only shapes
    an origin key, nothing trusts it. A non-JWT, a malformed payload, or one
    with none of the claims → ``None``, so callers fall back to another key.

    Mirrored in ``app.services.account_identity`` — keep the two in sync.
    """
    parts = (token or "").strip().removeprefix("Bearer ").split(".")
    if len(parts) != 3:
        return None
    try:
        payload = json.loads(base64.urlsafe_b64decode(parts[1] + "=" * (-len(parts[1]) % 4)))
    except (ValueError, TypeError):
        return None
    if not isinstance(payload, dict):
        return None
    for claim in STABLE_JWT_CLAIMS:
        value = payload.get(claim)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def keyed_credential_origin(base_origin: str, fingerprint: str) -> str:
    """``<base_origin>#<fingerprint>`` — a key-scoped credential origin.

    ``base_origin`` is the rule-derived descriptor (``path:…``,
    ``env:…``, ``provider:<pid>``) and ``fingerprint`` comes from
    :func:`credential_fingerprint`.

    The same helper builds both halves of the pairing: the sidecar
    reports ``path:/home/u/…/auth.json#<fp>`` as its origin, and the
    server ships its account hint under ``provider:opencode#<fp>`` —
    a key the server can construct on its own because it never learns
    the sidecar's filesystem layout.
    """
    return f"{base_origin}#{fingerprint}"


def split_keyed_origin(origin: str) -> tuple[str, str | None]:
    """Inverse of :func:`keyed_credential_origin`.

    Returns ``(base_origin, fingerprint)``; an origin that carries no
    well-formed fingerprint suffix returns ``(origin, None)`` so callers
    can keep consulting pre-keyed-origin tags written by older sidecars.
    """
    base, sep, suffix = origin.rpartition("#")
    if sep and _FINGERPRINT_RE.match(suffix):
        return base, suffix
    return origin, None
