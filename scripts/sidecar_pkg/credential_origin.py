"""Credential-origin, expiry and parsing helpers for the sidecar.

Split out of ``scripts/sidecar.py``. Helpers still owned by ``sidecar``
(``resolve_path``, ``custom_login_dirs``) and state tests patch on ``sidecar``
(``_KEYLESS_FILES_LOGGED``) are read back from that module at call time so
existing patches still apply. This module must not import ``scripts.sidecar``
at import time (circular import); the facade-based helpers require ``sidecar``
to be loaded.
"""

from __future__ import annotations

import json
import logging
import re
import time
from pathlib import Path
from typing import Any

from scripts.sidecar_pkg.expiry import expiry_seconds
from scripts.sidecar_pkg.offline_queue import _sidecar_attr

# Names other modules read.
__all__ = [
    "_FINGERPRINT_KEY_FIELDS",
    "_KEYLESS_FILES_LOGGED",
    "_STABLE_SUBJECT_FIELDS",
    "_expiry_seconds",
    "_is_expiry_key",
    "_key_glob",
    "_log_keyless_file_once",
    "_record_expiry",
    "_strip_jsonc",
    "credential_origin_for_provider",
    "expand_file_rule_paths",
    "expiry_seconds",
    "fingerprinted_credential_origin",
    "has_unexpired_token",
    "parse_simple_yaml",
    "read_kimi_cli_device_id",
    "resolve_paths",
]


def resolve_paths(path_str: str) -> list[Path]:
    """Like ``resolve_path``, but ``{{ENV_DIRS:VAR}}`` fans out to one path per
    directory in ``custom_login_dirs(VAR)`` (none when unset)."""
    match = re.search(r"{{ENV_DIRS:([^}]+)}}", path_str)
    if not match:
        return [p for p in [_sidecar_attr("resolve_path")(path_str)] if p]
    out = [
        _sidecar_attr("resolve_path")(path_str.replace(match.group(0), str(d)))
        for d in _sidecar_attr("custom_login_dirs")(match.group(1))
    ]
    return [p for p in out if p]


def has_unexpired_token(path: Path) -> bool:
    """Best-effort freshness probe: True when the file's JSON carries an
    '*expires*'/'*expiry*' key with a numeric epoch value still in the future
    (+60s skew). Unknown/absent/unparseable -> False (ordering falls back to
    mtime).

    A store that keeps several logins in one file nests the expiry inside each
    record rather than at the top level (the MiniMax Code app does), so a
    second pass looks one level into those records for the same shape. Both
    passes share one expiry-key predicate and one epoch reader, so a record
    the picker accepts is also a record the probe sees — and a millisecond
    epoch is read as milliseconds, not as a timestamp that is always ahead.
    """
    try:
        data = json.loads(path.read_text())
    except Exception:
        return False
    if not isinstance(data, dict):
        return False
    now = time.time()
    for key, val in data.items():
        if not _sidecar_attr("_is_expiry_key")(str(key)):
            continue
        moment = _sidecar_attr("_expiry_seconds")(val)
        if moment is not None and moment > now + 60:
            return True
    for mapping in data.values():
        if not isinstance(mapping, dict):
            continue
        for record in mapping.values():
            if not isinstance(record, dict):
                continue
            for key, val in record.items():
                if not _sidecar_attr("_is_expiry_key")(str(key)):
                    continue
                moment = _sidecar_attr("_expiry_seconds")(val)
                if moment is not None and moment > now + 60:
                    return True
    return False


def expand_file_rule_paths(paths: list) -> list:
    """Expand a file rule's path list to concrete existing files.

    Plain entries resolve exactly (existing behavior). Entries containing glob
    metacharacters (* ? [) are expanded against the filesystem — this applies
    to ANY file rule, so a future rule with a literal metachar in a filename
    would need escaping. Glob matches are sorted by (has_unexpired_token,
    mtime) ascending — expired files first, valid ones last, mtime ascending
    within each group. The scrape loop applies each file in order and later
    matches overwrite earlier ones, so the last file is the freshest *valid*
    credential (or the freshest expired one when nothing valid remains).
    """
    import glob as glob_module

    out: list[Path] = []
    for path_str in paths:
        for resolved in resolve_paths(path_str):
            if resolved in out:  # e.g. CLAUDE_CONFIG_DIR=~/.claude
                continue
            if any(c in str(resolved) for c in "*?["):
                try:
                    matches = sorted(
                        (Path(p) for p in glob_module.glob(str(resolved)) if Path(p).is_file()),
                        key=lambda p: (has_unexpired_token(p), p.stat().st_mtime),
                    )
                    out.extend(matches)
                except OSError:
                    logging.debug("File rule glob failed for %s", resolved, exc_info=True)
            elif resolved.exists():
                out.append(resolved)
    return out


def credential_origin_for_provider(provider_id: str) -> str:
    """Return the stable credential-origin descriptor the sidecar
    reports for a provider's blocked card.

    Phase 1 (PR #288 / #290): one origin per provider per cycle,
    ``f"provider:{provider_id}"``. The hint lookup in
    ``GenericCollector.collect_provider``'s block guard and the
    ``credential_origin`` field of the manifest ``blocked_origins``
    entry both go through this helper so the guard and the manifest
    can't drift apart.

    Phase 2 (#289): widens to a per-rule origin list. The two call
    sites stay the same; only this helper changes — that's the
    seam.
    """
    return f"provider:{provider_id}"


# Which providers get key-scoped origins (and why) is documented on
# ``FINGERPRINTED_ORIGIN_PROVIDERS`` in ``scripts/sidecar_pkg/identity.py`` —
# the server mirrors that set so it can answer ``provider:<pid>#<fp>``
# hints (#347, #349).
#
# Which candidate dict field carries that key, in preference order. Every
# provider in the set reports its credential under ``api_key`` except xai,
# whose rules map every source's bearer to ``xai_access`` — fingerprint
# ``api_key`` there and no suffix would be derivable at all.
#
# xai is keyed on a *stable claim of the access JWT* (``principal_id`` /
# ``sub``, see ``jwt_stable_subject``), not on either token: the access JWT
# expires in about six hours and rotates several times a day, and xAI issues a
# new refresh token on every refresh (#512) — whether Runway's keep-alive, the
# Grok / OpenCode CLI, or the server does it. Fingerprinting either token
# would mint a new origin, and strand the operator tag on the old one, on
# every renewal (#523). The claim is identical across all of them.
#
# Only when the bearer is not a JWT (or carries neither claim) does xai fall
# back to the refresh token and then the access token, in that order.
#
# The server's ``provider:xai#<fp>`` hint for a pasted bearer fingerprints the
# same claim (``_fingerprinted_credential_hints``), so it now answers file/CLI
# origins as well as the env candidate.
_FINGERPRINT_KEY_FIELDS: dict[str, tuple[str, ...]] = {
    "xai": ("xai_refresh", "xai_access"),
}

# Providers whose bearer is a JWT carrying a claim that outlives token
# rotation, mapped to the candidate field holding it. Tried before
# ``_FINGERPRINT_KEY_FIELDS``.
_STABLE_SUBJECT_FIELDS: dict[str, str] = {
    "xai": "xai_access",
}


def fingerprinted_credential_origin(
    base_origin: str, provider_id: str, candidate_tokens: dict[str, Any]
) -> str:
    """Return ``base_origin`` suffixed with the credential fingerprint where
    the provider needs a key-scoped origin, else ``base_origin`` unchanged.

    See ``FINGERPRINTED_ORIGIN_PROVIDERS`` for why. Callers pass the
    candidate token dict so the origin can be derived from the exact value
    that will be shipped; where a provider lists several candidate fields
    (see ``_FINGERPRINT_KEY_FIELDS``), the first one carrying a value wins.
    A candidate with none of them leaves the plain origin in place — there
    is no credential to disambiguate, which is also exactly what keeps
    non-key candidates (cookies, CLI-OAuth tokens, ``openrouter``'s
    cosmetic env vars) plain without a per-candidate opt-out.
    """
    from scripts.sidecar_pkg.identity import (
        FINGERPRINTED_ORIGIN_PROVIDERS,
        credential_fingerprint,
        jwt_stable_subject,
        keyed_credential_origin,
    )

    if provider_id not in FINGERPRINTED_ORIGIN_PROVIDERS:
        return base_origin

    fingerprint: str | None = None
    subject_field = _sidecar_attr("_STABLE_SUBJECT_FIELDS").get(provider_id)
    if subject_field:
        fingerprint = credential_fingerprint(
            jwt_stable_subject(str(candidate_tokens.get(subject_field) or ""))
        )
    if not fingerprint:
        for key_field in _sidecar_attr("_FINGERPRINT_KEY_FIELDS").get(provider_id, ("api_key",)):
            fingerprint = credential_fingerprint(str(candidate_tokens.get(key_field) or ""))
            if fingerprint:
                break
    if not fingerprint:
        return base_origin
    return keyed_credential_origin(base_origin, fingerprint)


def parse_simple_yaml(text: str) -> dict[str, Any]:
    """Parse the nested ``key: value`` / ``key:`` block subset of YAML.

    Enough for tools such as gh's ``hosts.yml`` without a YAML dependency:
    indentation nests, quotes and trailing ``# comments`` on plain values are
    stripped, and list items (``- x``) are ignored. Unlike a flat line scan,
    a key under one host can't be confused with the same key under another.
    """
    root: dict[str, Any] = {}
    stack: list[tuple[int, dict[str, Any]]] = [(-1, root)]
    for raw in text.splitlines():
        stripped = raw.strip()
        if not stripped or stripped.startswith("#") or stripped.startswith("- "):
            continue
        key, sep, value = stripped.partition(":")
        if not sep:
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        while len(stack) > 1 and stack[-1][0] >= indent:
            stack.pop()
        key = key.strip().strip("\"'")
        value = value.strip()
        if not value:
            child: dict[str, Any] = {}
            stack[-1][1][key] = child
            stack.append((indent, child))
            continue
        if value[0] in "\"'":
            closing = value.find(value[0], 1)
            value = value[1:closing] if closing > 0 else value[1:]
        elif " #" in value:
            value = value.split(" #", 1)[0].rstrip()
        stack[-1][1][key] = value
    return root


def read_kimi_cli_device_id(credential_path: Path) -> str | None:
    """Read only the device file beside this CLI credential directory."""
    from app.core.kimi_device import normalize_device_id

    try:
        with (credential_path.parent.parent / "device_id").open(encoding="ascii") as file:
            # Read beyond the 256-character limit (plus newline) to reject oversized IDs.
            value = file.read(259)
        return normalize_device_id(value)
    except (OSError, UnicodeError):
        return None


def _is_expiry_key(name):
    """Whether a key name holds an expiry timestamp."""
    lowered = name.lower()
    return "expires" in lowered or "expiry" in lowered


#: The epoch reader. The server has its own copy in ``app/core/expiry.py``;
#: the two are pinned together by
#: ``tests/unit/test_mapping_resolver_parity.py``.
_expiry_seconds = expiry_seconds


def _record_expiry(record):
    """The latest expiry a credential *record* carries, in epoch seconds.

    A credential store that keeps several logins in one file nests the expiry
    inside each record — the MiniMax Code app stores one record per build and
    region. Returns None when the record carries no expiry at all.
    """
    if not isinstance(record, dict):
        return None
    best = None
    for key, value in record.items():
        if not _sidecar_attr("_is_expiry_key")(str(key)):
            continue
        moment = _sidecar_attr("_expiry_seconds")(value)
        if moment is None:
            continue
        if best is None or moment > best:
            best = moment
    return best


def _key_glob(pattern: str) -> re.Pattern[str]:
    """Compile a mapping-key glob. ``*`` is the only special character and matches zero or
    more characters (dots and colons included) within ONE dict key. Same rule as
    ``CredentialProvider._key_glob`` on the server; ``?`` and ``[`` stay literal."""
    return re.compile(".*".join(re.escape(piece) for piece in pattern.split("*")))


def _strip_jsonc(text: str) -> str:
    """Drop ``//`` and ``/* */`` comments from JSONC, leaving string contents alone (a key
    like ``https://github.com:login`` contains ``//``)."""
    out: list[str] = []
    i, n, in_string = 0, len(text), False
    while i < n:
        c = text[i]
        if in_string:
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if c == '"':
                in_string = False
            i += 1
        elif c == '"':
            in_string = True
            out.append(c)
            i += 1
        elif c == "/" and text[i + 1 : i + 2] == "/":
            while i < n and text[i] not in "\r\n":
                i += 1
        elif c == "/" and text[i + 1 : i + 2] == "*":
            end = text.find("*/", i + 2)
            i = n if end == -1 else end + 2
        else:
            out.append(c)
            i += 1
    return "".join(out)


_KEYLESS_FILES_LOGGED: set[tuple[str, str]] = set()


def _log_keyless_file_once(provider_id: str, path: str) -> None:
    """INFO-log, once per process, that a rule's file exists but holds no credential."""
    logged = _sidecar_attr("_KEYLESS_FILES_LOGGED")
    key = (provider_id, path)
    if key in logged:
        return
    logged.add(key)
    logging.info(f"  [{provider_id}] {path}: file read but no credential keys found")
