"""Optional keep-alive for the MiniMax Code login (``~/.minimax/auth/<env>/<region>/mcode-public/``).

The MiniMax Code access token lives exactly twelve hours and only the MiniMax Code CLI or the
desktop app renews it, when it next runs. A host whose MiniMax Code has been idle for longer than
that is left with a dead login, and Runway's own MiniMax quota collection (the app's ``mmoat_...``
token against ``platform.minimax.io/v1/api/openplatform/coding_plan/remains``) fails with it. The
provider rotates the refresh token, so the server never refreshes a login a sidecar pushed
(``ROTATING_REFRESH_PROVIDERS`` in ``app/services/refresh_policy.py``): a server-side refresh would
rotate the token out from under the app and sign the user out.

This renewer renews the login **in the CLI's own file** and writes the result back, exactly as the
xAI, Claude Code and Codex renewers do. The request is the CLI's own: a form body of
``grant_type``, ``refresh_token``, ``client_id``, ``scope`` and ``audience`` against the account
service of the login's region (``account.minimax.io`` for ``en``, ``account.minimax.cn`` for ``cn``).

The store the CLI and the desktop app share has two files, and their ``generation`` counters must
stay equal -- the CLI answers ``status: "error"`` when they do not:

``auth.json``
    ``{"schemaVersion": 1, "records": {"<service>\\u0000<account>": {...}}}`` where the record
    holds ``accessToken``, ``refreshToken``, ``tokenType`` (``Bearer``), ``clientId``
    (``mcode-public``), ``scopes`` (``["agent.default"]``), ``audience`` (``agent-backend``),
    ``expiresAtMs`` (epoch milliseconds), ``generation`` and ``loginEpoch``. The service is
    ``com.minimax.mcode.oauth.<buildEnv>.<region>``.

``auth-state.json``
    ``{"schemaVersion": 2, "status": "authenticated", "storeKind": "file", ...,``
    ``"generation": <same number>, "expiresAtMs": <epoch ms>}``. ``storeKind`` may be
    ``"os-keyring"`` instead of ``"file"``, but only in a legacy ``schemaVersion`` 1 state. Current
    MiniMax Code (CLI 0.7.6, desktop 3.1.6) has only the file store and rewrites such a state
    to an anonymous file-store state when it starts, which signs that login out. Such a login
    is skipped here, not renewed.

A sibling ``refresh/`` directory holds the CLI's staged credential while it refreshes; a pending
credential there means the app is mid-refresh and this renewer stays out of the way.

The write-back updates only the token fields, the expiry and the status. The ``generation`` is
deliberately left alone on both sides: the two files must never disagree, and a write that bumped
one of them would break the login for the user. The state's ``status`` becomes ``authenticated``
again (the app reads the live/expired state from the credential's expiry, not from that field).

A write that could not be saved is queued and retried as a *save* -- never as a new exchange, so
a refresh token is never spent twice. The queue keeps the renewer ``due``, which is what lets the
keep-alive thread give the repair a tick. The renewal loop is the shared ``LoginRenewer`` in
``renewal_engine.py``.

``MiniMaxCodeRenewer`` plugs into ``KeepAliveThread`` (``--keep-alive`` / ``"keep_alive": true``).
It never logs token material.
"""

import json
import logging
import os
import threading
import time
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from scripts.sidecar_pkg.oauth_renewal import (
    RefreshRejectedError,
    atomic_replace_json,
    send_token_request,
)
from scripts.sidecar_pkg.oauth_renewal import recently_written as _recently_written
from scripts.sidecar_pkg.renewal_engine import LoginRenewer

__all__ = ["MiniMaxCodeRenewer", "RefreshRejectedError"]

logger = logging.getLogger(__name__)

# The account service per region -- the CLI's own table (MiniMax Code 0.7.6).
TOKEN_ENDPOINT_BY_REGION = {
    "cn": "https://account.minimax.cn/oauth2/token",
    "en": "https://account.minimax.io/oauth2/token",
}
DEFAULT_REGION = "en"
# The public client the CLI registers with; there is no client secret.
CLIENT_ID = "mcode-public"
SCOPE = "agent.default"
AUDIENCE = "agent-backend"
USER_AGENT = "runway-sidecar"

# The prefix of the record key in ``auth.json``: ``<service>\u0000<account>``.
SERVICE_PREFIX = "com.minimax.mcode.oauth."
CLIENT_DIR = "mcode-public"
STATE_FILE = "auth-state.json"
CREDENTIAL_FILE = "auth.json"
# The CLI stages a credential here while it refreshes.
PENDING_REFRESH_FILE = ("refresh", CREDENTIAL_FILE)

# The access token lives twelve hours; renew well before it lapses, and long before the CLI's own
# 30-second validity window, so the two renewers never race.
LEAD_SECONDS = 90 * 60
REQUEST_TIMEOUT_SECONDS = 15
# A file written this recently was written by the app itself: leave it be.
RECENT_WRITE_SECONDS = 30

# The states of ``auth-state.json`` whose login this renewer may renew. Anything else (a login
# being set up, signed out, or mid-refresh) is left alone.
RENEWABLE_STATES = frozenset({"authenticated", "expired"})


def token_endpoint(region: str | None) -> str:
    """The token endpoint for a login's region.

    ``MCODE_OAUTH_TOKEN_ENDPOINT`` overrides it -- the CLI honours the same variable, and it is
    what makes a local stub server possible in the tests.
    """
    override = os.environ.get("MCODE_OAUTH_TOKEN_ENDPOINT", "").strip()
    if override:
        return override
    return TOKEN_ENDPOINT_BY_REGION.get(
        (region or "").lower(), TOKEN_ENDPOINT_BY_REGION[DEFAULT_REGION]
    )


@dataclass
class Login:
    """One MiniMax Code OAuth login found in an ``auth.json``."""

    path: Path
    state_path: Path
    record_key: str
    region: str
    access: str
    refresh: str
    expires_at: float | None  # epoch seconds
    generation: int


def _key(login: Login) -> tuple[str, str]:
    """Identity of a login for the renewer's memos: the same file reached through two paths
    (``~/.minimax`` and a symlink to it) is one login."""
    return (os.path.realpath(login.path), login.record_key)


def read_state(state_path: Path) -> dict[str, Any] | None:
    """The parsed ``auth-state.json``; None when it is missing or unreadable."""
    try:
        data = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _region_from_path(path: Path) -> str | None:
    """The region of ``.../auth/<buildEnv>/<region>/mcode-public/auth.json``."""
    if path.parent.name != CLIENT_DIR:
        return None
    region = path.parent.parent.name
    return region or None


def read_logins(path: Path) -> list[Login]:
    """Every renewable MiniMax Code OAuth record in *path*.

    A record without a refresh token is not a renewable login and is skipped. The region's
    directory decides which account service the login belongs to; the state file's own ``region``
    overrides it (see :meth:`MiniMaxCodeRenewer._discovered`), because the app writes both.
    """
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    records = data.get("records") if isinstance(data, dict) else None
    if not isinstance(records, dict):
        return []
    region = _region_from_path(path)
    logins: list[Login] = []
    for record_key, record in records.items():
        if not isinstance(record_key, str) or not record_key.startswith(SERVICE_PREFIX):
            continue
        if not isinstance(record, dict):
            continue
        refresh = record.get("refreshToken")
        if not isinstance(refresh, str) or not refresh:
            continue
        expires = record.get("expiresAtMs")
        generation = record.get("generation")
        access = record.get("accessToken")
        logins.append(
            Login(
                path=path,
                state_path=path.parent / STATE_FILE,
                record_key=record_key,
                region=region or DEFAULT_REGION,
                access=access if isinstance(access, str) else "",
                refresh=refresh,
                expires_at=expires / 1000 if isinstance(expires, (int, float)) else None,
                generation=generation if isinstance(generation, int) else -1,
            )
        )
    return logins


def login_due(login: Login, *, now: float | None = None, lead: int = LEAD_SECONDS) -> bool:
    """True when the access token is within ``lead`` seconds of expiry.

    An unreadable expiry counts as due -- let the provider decide.
    """
    if login.expires_at is None:
        return True
    return login.expires_at <= (time.time() if now is None else now) + lead


def recently_written(path: Path, *, now: float | None = None) -> bool:
    return _recently_written(path, window=RECENT_WRITE_SECONDS, now=now)


def _pending_refresh_present(login: Login) -> bool:
    """Whether the app has a credential staged for commit (it is mid-refresh)."""
    return login.path.parent.joinpath(*PENDING_REFRESH_FILE).exists()


def _app_is_refreshing(state: dict[str, Any], login: Login) -> bool:
    """Whether the app is mid-refresh: the state carries a refresh, or a credential is staged."""
    if state.get("refresh"):
        return True
    return _pending_refresh_present(login)


def request_refresh(login: Login) -> dict[str, Any]:
    """Exchange a refresh token the way the MiniMax Code CLI does.

    Raises ``RefreshRejectedError`` on 400/401/403 (expired, reused or revoked token) and
    ``OSError`` for anything transient (408/429/5xx, a bad body) -- callers back off.
    """
    body = urllib.parse.urlencode(
        {
            "grant_type": "refresh_token",
            "refresh_token": login.refresh,
            "client_id": CLIENT_ID,
            "scope": SCOPE,
            "audience": AUDIENCE,
        }
    ).encode()
    req = urllib.request.Request(  # noqa: S310 - fixed https endpoint
        token_endpoint(login.region),
        data=body,
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
        },
        method="POST",
    )
    data = send_token_request(req, timeout=REQUEST_TIMEOUT_SECONDS, error_field="code")
    token_type = data.get("token_type")
    if not isinstance(token_type, str) or token_type.lower() != "bearer":
        raise OSError("token response had no Bearer token type")
    expires_in = data.get("expires_in")
    if not isinstance(expires_in, (int, float)) or expires_in <= 0:
        raise OSError("token response had no expires_in")
    # A scope that is present but does not carry the grant the CLI needs is a different grant:
    # writing it would break the login the app holds.
    scope = data.get("scope")
    if isinstance(scope, str) and SCOPE not in scope.split():
        raise OSError("token response carried an unexpected scope")
    return data


def write_back(login: Login, response: dict[str, Any]) -> str:
    """Write the renewed tokens into the login's files: ``"written"``, ``"superseded"`` or ``"failed"``.

    Both files are re-read first. If the credential's refresh token or generation is no longer the
    one we exchanged, the app refreshed concurrently and our result is stale -- drop it. Only the
    token fields and the expiry change; the ``generation`` stays as it is on both sides, so the
    pair the CLI reads stays consistent.

    A credential that already carries exactly this result means our own earlier write landed and
    only the state file is still behind it (the state write failed): the state is brought up to
    date and the credential is left alone.
    """
    try:
        data = json.loads(login.path.read_text(encoding="utf-8"))
        mode = login.path.stat().st_mode & 0o777
    except (OSError, ValueError):
        return "failed"
    records = data.get("records") if isinstance(data, dict) else None
    if not isinstance(records, dict):
        return "failed"
    record = records.get(login.record_key)
    if not isinstance(record, dict):
        return "superseded"
    if record.get("generation") != login.generation:
        return "superseded"

    new_access = str(response["access_token"])
    # The endpoint rotates the refresh token; keep the new one, or the old one when it returns none.
    new_refresh = str(response.get("refresh_token") or login.refresh)
    current_refresh = record.get("refreshToken")
    if current_refresh == login.refresh:
        credential_written = False
    elif current_refresh == new_refresh and record.get("accessToken") == new_access:
        credential_written = True  # our own earlier write landed; only the state is behind
    else:
        return "superseded"

    state = read_state(login.state_path)
    if state is None:
        return "failed"
    # The state's generation names the active credential; a mismatch means the app moved on.
    if state.get("generation") != login.generation:
        return "superseded"
    if state.get("status") not in RENEWABLE_STATES:
        return "superseded"
    if _app_is_refreshing(state, login):
        return "superseded"  # the app is mid-refresh

    if not credential_written:
        expires_at_ms = int(time.time() * 1000 + float(response["expires_in"]) * 1000)
        record["accessToken"] = new_access
        record["refreshToken"] = new_refresh
        record["tokenType"] = str(response.get("token_type") or "Bearer")
        record["expiresAtMs"] = expires_at_ms
        if not atomic_replace_json(login.path, data, mode, prefix=".auth-"):
            return "failed"
    else:
        # Our own earlier write landed: the credential carries the expiry it was given, and the
        # state takes that same value -- the two files must not disagree about it.
        expires_at_ms = record.get("expiresAtMs")
        if not isinstance(expires_at_ms, int):
            expires_at_ms = int(time.time() * 1000 + float(response["expires_in"]) * 1000)

    state["expiresAtMs"] = expires_at_ms
    # The token is fresh again, so the login is authenticated; the app reads the live/expired
    # state from the credential's expiry, not from this field.
    state["status"] = "authenticated"
    try:
        state_mode = login.state_path.stat().st_mode & 0o777
    except OSError:
        state_mode = 0o600
    if not atomic_replace_json(login.state_path, state, state_mode, prefix=".state-"):
        return "failed"
    return "written"


# One renewal at a time, process-wide: a keep-alive toggled off and on quickly can leave the old
# thread mid-refresh while its replacement starts. Serialised, the second finds the login already
# renewed (no longer due) and does nothing.
_RENEW_LOCK = threading.Lock()


class MiniMaxCodeRenewer(LoginRenewer):
    """Renews the MiniMax Code login in every ``auth.json`` the sidecar discovers."""

    name = "minimax"
    label = "MiniMax Code"
    login_hint = "`mcode login`"
    # The credential and the state file are written separately: a save can land the credential
    # and fail on the state, leaving the login no longer due. Queued saves are therefore retried
    # over every known login, before the due-login loop, and keep the renewer due.
    pending_mode = "separate"
    pending_makes_due = True

    def __init__(self, targets: Callable[[], list[Path]]) -> None:
        super().__init__(targets, logger=logger, lock=_RENEW_LOCK)
        # The logins skipped for their store kind, so the note is logged once per login.
        self._skipped_noted: set[str] = set()

    def _discovered(self) -> list[tuple[Login, dict[str, Any]]]:
        """Every login the sidecar discovers, with the state file that belongs to it."""
        found: list[tuple[Login, dict[str, Any]]] = []
        seen: set[str] = set()
        for path in self._targets():
            real = os.path.realpath(path)
            if real in seen:  # one file reachable through two paths: renew it once
                continue
            seen.add(real)
            state = read_state(Path(path).parent / STATE_FILE)
            if state is None:
                # Without the state file the pair cannot be kept consistent, so the login is left
                # to the app.
                logger.debug("MiniMax Code keep-alive: no %s next to %s", STATE_FILE, path)
                continue
            for login in read_logins(Path(path)):
                # The state file names the region the app itself uses; it wins over the
                # directory's name -- but only when it names a region we know, so a typo or a
                # new region falls back to the directory instead of to the wrong account service.
                region = state.get("region")
                if isinstance(region, str) and region.strip().lower() in TOKEN_ENDPOINT_BY_REGION:
                    login.region = region.strip().lower()
                found.append((login, state))
        return found

    def _read_logins(self, path: Path) -> list[Login]:
        return read_logins(path)

    def _known_logins(self) -> list[Login]:
        return [login for login, _state in self._discovered()]

    def _login_key(self, login: Login) -> tuple[str, str]:
        return _key(login)

    def _login_due(self, login: Login) -> bool:
        return login_due(login)

    def _was_recently_written(self, login: Login) -> bool:
        return recently_written(login.path)

    def _request_refresh(self, login: Login) -> dict[str, Any]:
        return request_refresh(login)

    def _write_back(self, login: Login, response: dict[str, Any]) -> str:
        return write_back(login, response)

    def _pending_is_stale(self, login: Login, spent: str, response: dict[str, Any]) -> bool:
        # Our own earlier write may have landed the credential (new refresh and access token)
        # while only the state file stayed behind: that answer is still valid.
        return login.refresh != spent and login.access != str(response["access_token"])

    def _note_skipped(self, login: Login, state: dict[str, Any]) -> None:
        real = os.path.realpath(login.path)
        if real in self._skipped_noted:
            return
        self._skipped_noted.add(real)
        if state.get("storeKind") == "os-keyring" and state.get("schemaVersion") == 1:
            logger.info(
                "MiniMax Code keep-alive: the login in %s is a legacy os-keyring "
                "login, which MiniMax Code signs out when it next starts; sign in "
                "again and the keep-alive takes over the file-store login",
                login.path,
            )
        else:
            logger.info(
                "MiniMax Code keep-alive: the login in %s has store kind %r, which "
                "the keep-alive does not renew",
                login.path,
                state.get("storeKind"),
            )

    def _renewable(self, login: Login, state: dict[str, Any]) -> bool:
        """Whether the app's state allows this renewer to touch the login at all."""
        if state.get("storeKind") != "file":
            self._note_skipped(login, state)
            return False
        if state.get("status") not in RENEWABLE_STATES:
            return False
        # The state's generation names the active credential.
        if login.generation != state.get("generation"):
            return False
        # The app is mid-refresh: it owns the login until it commits.
        return not _app_is_refreshing(state, login)

    def _due_logins(self) -> list[Login]:
        logins: list[Login] = []
        for login, state in self._discovered():
            if self._renewable(login, state) and self._is_due_login(login):
                logins.append(login)
        return logins
