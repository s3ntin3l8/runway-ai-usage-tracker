"""Which login in Grok's ``auth.json`` the sidecar uses.

Grok Build 2.x signs in through Cursor and stores that login under
``cursor::session``, next to or instead of the older xAI OIDC scope entry. The
Cursor entry is preferred while its token is valid. It names no account
(``email`` is null and ``user_id`` must not be one), so the server resolves it,
and its usage events carry the login's credential origin until then.

The keep-alive renewer stays on ``grok_scope_entry`` (xAI entries only).
"""

from __future__ import annotations

import base64
import json
import os
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from scripts.sidecar_pkg.expiry import expiry_seconds
from scripts.sidecar_pkg.offline_queue import _sidecar_attr
from scripts.sidecar_pkg.xai_renewer import grok_scope_entry, jwt_expiry_epoch

CURSOR_ENTRY_KEY = "cursor::session"
# Mirrors app/services/collectors/xai.py (the sidecar cannot import ``app`` here);
# tests/unit/test_grok_unified_login.py asserts the two stay equal.
CURSOR_ISSUER = "https://authentication.cursor.sh"


def is_cursor_token(token: Any) -> bool:
    """Whether an access JWT says Cursor issued it (signature not verified)."""
    try:
        payload = str(token).split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        return str(claims["iss"]).rstrip("/") == CURSOR_ISSUER
    except (IndexError, ValueError, KeyError, TypeError):
        return False


def _expired(entry: dict[str, Any]) -> bool:
    """The token's ``exp``, else the entry's ``expires_at``; unknown is not expired."""
    expiry = jwt_expiry_epoch(str(entry.get("key")))
    if expiry is None:
        raw = entry.get("expires_at")
        expiry = expiry_seconds(raw)
        if expiry is None and isinstance(raw, str):
            try:
                expiry = datetime.fromisoformat(raw.replace("Z", "+00:00")).timestamp()
            except ValueError:
                return False
    return expiry is not None and expiry <= time.time()


def _cursor_entry(data: Any) -> dict[str, Any] | None:
    entry = data.get(CURSOR_ENTRY_KEY) if isinstance(data, dict) else None
    return entry if isinstance(entry, dict) and entry.get("key") else None


def grok_login_entry(data: Any) -> dict[str, Any] | None:
    """The entry the credential card and the event identity both use.

    A valid unified login wins, then the xAI entry. An expired unified login is
    still returned when there is no xAI token, so the server can report that the
    sign-in expired.
    """
    unified = _cursor_entry(data)
    if unified and not _expired(unified):
        return unified
    xai = grok_scope_entry(data)
    if xai and xai.get("key"):
        return xai
    return unified or xai


def is_unified_entry(data: Any, entry: dict[str, Any] | None) -> bool:
    return entry is not None and isinstance(data, dict) and entry is data.get(CURSOR_ENTRY_KEY)


def grok_credential_origin(path: str | Path, unified: bool, tokens: dict[str, Any]) -> str:
    """The card's origin. A unified login gets its own ``file:`` lineage, so a tag
    on the file's xAI login never carries over to it (nor the reverse)."""
    scheme = "file" if unified else "path"
    return _sidecar_attr("fingerprinted_credential_origin")(
        f"{scheme}:{Path(path).resolve()}", "xai", tokens
    )


def unresolved_unified_origin() -> str | None:
    """The origin of the host's unified Grok login when its file names no account."""
    path = (
        Path(os.path.expanduser(os.environ.get("GROK_HOME") or "~/.grok")) / "auth.json"
    ).resolve()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    entry = grok_login_entry(data)
    if entry is None or not is_unified_entry(data, entry) or entry.get("email"):
        return None
    return grok_credential_origin(path, True, {"xai_access": entry["key"]})
