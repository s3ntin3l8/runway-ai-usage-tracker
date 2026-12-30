"""Optional keep-alive for the Claude Code login (``~/.claude/.credentials.json``).

The Claude access token lives eight hours and only Claude Code renews it, when it next runs.
Anthropic rotates the refresh token on **every** refresh and each one is strictly single-use
(reusing a rotated-away token answers ``400 invalid_grant``; the newest one keeps working). The
server therefore never refreshes a login a sidecar pushed (``ROTATING_REFRESH_PROVIDERS`` in
``app/services/refresh_policy.py``). So the machine renews it itself: this renewer refreshes the
token shortly before it lapses and **writes the result back into Claude Code's own file**.

Verified against a throwaway login (issue #576): Claude Code accepts a file we rewrote, and a
*running* session re-reads it rather than clobbering it with stale in-memory tokens.

The request is Claude Code's own: a JSON body (with the login's ``scope`` when the file has one)
and no header but ``Content-Type`` (plus a neutral ``User-Agent``). The shape matters — the
form-encoded body with extra ``User-Agent`` / ``anthropic-beta`` headers that the server used
before was answered with 429 every time.

``AnthropicRenewer`` plugs into ``KeepAliveThread`` (``--keep-alive`` / ``"keep_alive": true``).
It only touches ``claudeAiOauth`` (the sibling ``mcpOAuth`` block, which Claude Code also writes,
and every other key survive), writes atomically, and never logs token material. The renewal
loop itself (due checks, rejected-token and unsaved-answer memos, write-back retry) is the
shared ``LoginRenewer`` in ``renewal_engine.py``.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from scripts.sidecar_pkg.claude_renewal_lock import claude_renewal_lock
from scripts.sidecar_pkg.oauth_renewal import (
    RefreshRejectedError,
    atomic_replace_json,
    send_token_request,
)
from scripts.sidecar_pkg.oauth_renewal import recently_written as _recently_written
from scripts.sidecar_pkg.renewal_engine import LoginRenewer

__all__ = ["AnthropicRenewer", "RefreshRejectedError"]

logger = logging.getLogger(__name__)

# Mirrors app/services/token_refresher.py (the sidecar cannot import ``app``);
# tests/unit/test_anthropic_renewer.py asserts the two stay equal.
TOKEN_ENDPOINT = "https://platform.claude.com/v1/oauth/token"
CLIENT_ID = "9d1c250a-e61b-44d9-88ed-5944d1962f5e"  # pragma: allowlist secret
USER_AGENT = "runway-sidecar"

# Renew shortly before the token lapses so a push never carries a dead token and a running
# Claude Code normally still finds it fresh.
LEAD_SECONDS = 15 * 60
REQUEST_TIMEOUT_SECONDS = 15
# A file written this recently was just written by Claude Code itself (or another renewer):
# leave it alone so two refreshes never race for one single-use token.
RECENT_WRITE_SECONDS = 30
# Used when a refresh response carries no ``expires_in`` (never seen): short, so we look again soon.
FALLBACK_EXPIRES_IN = 3600


class RenewalTarget(Protocol):
    """Optional secondary credential store, without coupling the file renewer to it."""

    def due(self) -> bool:
        raise NotImplementedError

    def renew(self) -> bool:
        raise NotImplementedError


@dataclass
class Login:
    """The Claude login found in one credentials file."""

    path: Path
    refresh: str
    expires_ms: float | None
    scopes: tuple[str, ...]


def read_login(path: Path) -> Login | None:
    """The renewable login in *path*, or None (unreadable, no ``claudeAiOauth``, no refresh token)."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    oauth = data.get("claudeAiOauth") if isinstance(data, dict) else None
    if not isinstance(oauth, dict):
        return None
    refresh = oauth.get("refreshToken")
    if not isinstance(refresh, str) or not refresh:
        return None
    expires = oauth.get("expiresAt")
    scopes = oauth.get("scopes")
    return Login(
        path=path,
        refresh=refresh,
        expires_ms=float(expires) if isinstance(expires, int | float) else None,
        scopes=tuple(s for s in scopes if isinstance(s, str)) if isinstance(scopes, list) else (),
    )


def login_due(login: Login, *, now: float | None = None, lead: int = LEAD_SECONDS) -> bool:
    """True when the access token is within ``lead`` seconds of expiry; unreadable counts as due.

    Claude access tokens are opaque (not JWTs), so ``expiresAt`` is the only clock there is.
    """
    if login.expires_ms is None:
        return True
    return login.expires_ms / 1000 <= (time.time() if now is None else now) + lead


def recently_written(path: Path, *, now: float | None = None) -> bool:
    return _recently_written(path, window=RECENT_WRITE_SECONDS, now=now)


def request_refresh(refresh_token: str, scopes: tuple[str, ...] = ()) -> dict[str, Any]:
    """Exchange a refresh token the way Claude Code does.

    Raises ``RefreshRejectedError`` on 400/401/403 (a dead or already-used token) and ``OSError``
    for anything transient (408/429/5xx, a bad body) — callers back off, never hammer.
    """
    payload = {
        "grant_type": "refresh_token",
        "refresh_token": refresh_token,
        "client_id": CLIENT_ID,
    }
    if scopes:
        # The login's own scopes, as Claude Code sends them. With none known, send none: the
        # endpoint then grants the login's default set, while an explicit list can be rejected
        # for a login that was granted fewer.
        payload["scope"] = " ".join(scopes)
    req = urllib.request.Request(  # noqa: S310 - fixed https endpoint
        TOKEN_ENDPOINT,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "User-Agent": USER_AGENT},
        method="POST",
    )
    return send_token_request(req, timeout=REQUEST_TIMEOUT_SECONDS, error_field="type")


def write_back(login: Login, response: dict[str, Any]) -> str:
    """Write the renewed tokens into the file: ``"written"``, ``"superseded"`` or ``"failed"``.

    The file is re-read first: if its refresh token is no longer the one we exchanged, Claude Code
    renewed concurrently and our result is stale — drop it. Only ``claudeAiOauth.accessToken``,
    ``refreshToken``, ``expiresAt`` and ``refreshTokenExpiresAt`` (and ``scopes`` when the
    response returns them) change; everything else survives, and the file keeps its mode.
    """
    try:
        data = json.loads(login.path.read_text(encoding="utf-8"))
        mode = login.path.stat().st_mode & 0o777
    except (OSError, ValueError):
        return "failed"
    oauth = data.get("claudeAiOauth") if isinstance(data, dict) else None
    if not isinstance(oauth, dict) or oauth.get("refreshToken") != login.refresh:
        return "superseded"

    now = time.time()
    oauth["accessToken"] = str(response["access_token"])
    # The old token is spent the moment the endpoint answered: always keep the new one.
    oauth["refreshToken"] = str(response.get("refresh_token") or login.refresh)
    expires_in = response.get("expires_in")
    if not isinstance(expires_in, int | float) or expires_in <= 0:
        # Never let an odd value cost us the new tokens: the old refresh token is already spent.
        expires_in = FALLBACK_EXPIRES_IN
    oauth["expiresAt"] = int((now + float(expires_in)) * 1000)
    refresh_expires_in = response.get("refresh_token_expires_in")
    if isinstance(refresh_expires_in, int | float) and refresh_expires_in > 0:
        oauth["refreshTokenExpiresAt"] = int((now + float(refresh_expires_in)) * 1000)
    scope = response.get("scope")
    if isinstance(scope, str) and scope.split():
        oauth["scopes"] = scope.split()
    return "written" if atomic_replace_json(login.path, data, mode, prefix=".cred-") else "failed"


# One renewal at a time, process-wide: a keep-alive toggled off and on quickly can leave the old
# thread mid-refresh while its replacement starts. Anthropic refresh tokens are single-use, so two
# concurrent refreshes of the same token would race; serialised, the second finds the login
# already renewed (no longer due) and does nothing.
_RENEW_LOCK = threading.Lock()


class AnthropicRenewer(LoginRenewer):
    """Renews the Claude Code login in every credentials file the sidecar discovers."""

    name = "anthropic"
    label = "Claude Code"
    login_hint = "`claude auth login`"

    def __init__(
        self, targets: Callable[[], list[Path]], *, keychain: RenewalTarget | None = None
    ) -> None:
        super().__init__(targets, logger=logger, lock=_RENEW_LOCK)
        self.keychain = keychain

    def _read_logins(self, path: Path) -> list[Login]:
        login = read_login(path)
        return [login] if login is not None else []

    def _login_key(self, login: Login) -> str:
        return os.path.realpath(login.path)

    def _login_due(self, login: Login) -> bool:
        return login_due(login)

    def _was_recently_written(self, login: Login) -> bool:
        return recently_written(login.path)

    def _request_refresh(self, login: Login) -> dict[str, Any]:
        return request_refresh(login.refresh, login.scopes)

    def _write_back(self, login: Login, response: dict[str, Any]) -> str:
        return write_back(login, response)

    def due(self) -> bool:
        return super().due() or (self.keychain is not None and self.keychain.due())

    def renew(self) -> bool:
        """Renew every due login; True unless one failed. Nothing due is not a failure."""
        # The two sweeps serialize separately; each re-reads under the shared lock.
        with _RENEW_LOCK:
            with claude_renewal_lock() as acquired:
                if not acquired:
                    return False
                ok = self._renew_due_logins()
            if self.keychain is not None:
                ok = self.keychain.renew() and ok
            return ok
