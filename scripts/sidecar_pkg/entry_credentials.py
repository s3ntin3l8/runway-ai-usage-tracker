"""Every entry of one credential file as its own credential (#536).

For a file rule flagged ``every_entry``: ``get_nested`` returns the first match of a
wildcard, so a file holding several accounts would yield only one of them.

An entry key can carry a login (``https://github.com:<login>``). It is used to
tell entries apart and is hashed into the origin; never log or send it.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from scripts.sidecar_pkg.identity import credential_fingerprint, keyed_credential_origin
from scripts.sidecar_pkg.offline_queue import _sidecar_attr


def _matches(data: Any, parts: list[str], entry: str | None) -> Iterator[tuple[str, str]]:
    """``(entry_key, value)`` for every string at ``parts``, walking like ``get_nested``.

    The entry key is the key a glob matched, or the first key of a path without one.
    """
    if not isinstance(data, dict):
        return
    for i in range(len(parts), 0, -1):
        head, rest = ".".join(parts[:i]), parts[i:]
        glob = "*" in head
        if glob:
            pattern = _sidecar_attr("_key_glob")(head)
            keys = sorted(k for k in data if isinstance(k, str) and pattern.fullmatch(k))
        else:
            keys = [head] if head in data else []
        found = False
        for key in keys:
            # A glob's key replaces the literal key that led to it (a container).
            matched = key if glob else entry or key
            if rest:
                for match in _matches(data[key], rest, matched):
                    found = True
                    yield match
            elif isinstance(data[key], str) and data[key]:
                found = True
                yield matched, data[key]
        if found:
            return


def entry_candidates(data: Any, mapping: dict[str, str]) -> list[tuple[str, dict[str, str]]]:
    """``(entry_key, {target: token})`` per distinct token, in the mapping's preference order.

    One candidate per entry key and per token: a second token under an entry already
    taken is that account's leftover, and one token under two entries is one credential.
    For rules whose mapping yields a single credential field.
    """
    candidates: dict[str, dict[str, str]] = {}
    seen: set[str] = set()
    for key_path, target in mapping.items():
        for alternative in key_path.split("|"):
            for entry, token in _matches(data, alternative.split("."), None):
                if entry not in candidates and token not in seen:
                    candidates[entry] = {target: token}
                    seen.add(token)
    return list(candidates.items())


def entry_origin(base_origin: str, entry_key: str) -> str:
    """``base_origin`` scoped to one entry. Hashes the key, not the token, which rotates."""
    fingerprint = credential_fingerprint(entry_key)
    return keyed_credential_origin(base_origin, fingerprint) if fingerprint else base_origin
