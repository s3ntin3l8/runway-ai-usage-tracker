"""Pieces shared by the sidecar's OAuth login renewers (xAI, Claude Code, Codex, MiniMax).

Each renewer refreshes a CLI's login and writes the result back into the CLI's own
credentials file, so the CLI stays logged in even though the provider rotates refresh tokens.
Only the parts that are genuinely provider-independent live here.
"""

import contextlib
import json
import os
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from scripts.sidecar_pkg import win_acl


class RefreshRejectedError(Exception):
    """The token endpoint refused the refresh token (``invalid_grant`` etc.)."""


def response_error_code(raw: bytes, *, field: str | None = "code") -> str:
    """The OAuth error code of a rejected token response; an unreadable body leaves it blank."""
    code = ""
    with contextlib.suppress(ValueError, AttributeError, OSError):
        err = json.loads(raw).get("error")
        if isinstance(err, dict) and field is not None:
            err = err.get(field)
        code = str(err or "")[:60]
    return code


def send_token_request(
    request: urllib.request.Request,
    *,
    timeout: float,
    error_field: str | None = "code",
) -> dict[str, Any]:
    """Send a refresh-token grant and return the parsed response.

    A 400/401/403 answer is a rejection (``RefreshRejectedError``); anything transient
    (408/429/5xx, a network failure, an unreadable or unusable body) is an ``OSError`` so
    callers back off instead of hammering the endpoint.
    """
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:  # noqa: S310
            data = json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        code = response_error_code(exc.read(), field=error_field)
        if exc.code in (400, 401, 403):
            raise RefreshRejectedError(f"HTTP {exc.code} {code}".strip()) from None
        raise OSError(f"HTTP {exc.code}") from None
    except ValueError as exc:
        raise OSError("unreadable token response") from exc
    if not isinstance(data, dict) or not data.get("access_token"):
        raise OSError("token response had no access_token")
    return data


def recently_written(path: Path, *, window: float = 30.0, now: float | None = None) -> bool:
    """True when *path* was written less than *window* seconds ago.

    A file written that recently was just written by the CLI itself (or another renewer):
    leave it alone so two refreshes never race for one single-use token.
    """
    try:
        age = (time.time() if now is None else now) - path.stat().st_mtime
    except OSError:
        return False
    return age < window


def atomic_replace_json(
    path: Path, data: Any, mode: int, *, prefix: str = ".cred-", keep_acl: bool = False
) -> bool:
    """Replace *path* with *data* atomically, keeping *mode*; False if it could not be written.

    A temp file is created in the same directory (so ``os.replace`` is atomic) and the *real* file
    is replaced, not a dotfile-manager symlink pointing at it. A failed write leaves no temp file.
    With *keep_acl* the new file also gets the original's Windows access list, or nothing is
    written.
    """
    target = Path(os.path.realpath(path))
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=prefix, suffix=".tmp")
        # newline="\n": text mode would write "\r\n" on Windows. The MiniMax Code app's files were
        # observed as LF there (the other renewers' CLIs are unverified on Windows), and a renewal
        # must not change a file's line endings under the CLI that owns it.
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            # Before the content: the temp file starts with the folder's inherited access list.
            if keep_acl and not win_acl.copy_dacl(target, Path(tmp)):
                raise OSError("could not copy the access list")
            json.dump(data, f, indent=2)
        os.chmod(tmp, mode)
        os.replace(tmp, target)
    except OSError:
        # Best-effort cleanup of our temp file; the write already failed, nothing else to do.
        if tmp is not None:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
        return False
    return True
