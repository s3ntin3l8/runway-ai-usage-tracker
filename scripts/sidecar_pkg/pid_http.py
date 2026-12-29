"""Sidecar PID-file handling, signal setup and signed HTTP posting.

Split out of scripts/sidecar.py. Names tests patch on scripts.sidecar
(get_pid_file_path, get_hostname, _pid_is_alive, _process_start_token) and the
sidecar module state it writes (_daemon_running, _windows_cred_cache) are read
and written through the sidecar facade at call time, so patches still reach the
moved code. cleanup() and signal_handler() call the facade and therefore require
the sidecar module to be loaded; standalone helpers such as build_ssl_context()
and human_delta() do not. Internal calls between moved helpers
(_pid_was_recycled -> _pid_id_path, setup_signal_handlers -> signal_handler)
resolve pid_http's own globals, so tests patch those on pid_http. This module
must not import scripts.sidecar at import time (circular import).
"""

from __future__ import annotations

import datetime
import json
import logging
import os
import platform
import signal
import ssl
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any
from urllib import error, request

from scripts.sidecar_pkg import exit_diagnostics
from scripts.sidecar_pkg import transport as server_http
from scripts.sidecar_pkg.offline_queue import _facade, _sidecar_attr

_pid_file_path: Path | None = None

# How long an empty lock file counts as a starter that has not written its PID yet.
_EMPTY_LOCK_GRACE_SECONDS = 5.0
_EMPTY_LOCK_POLL_SECONDS = 0.1


def _subprocess_creationflags() -> int:
    """Hide console windows opened by child commands on Windows."""
    if platform.system() == "Windows":
        return getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return 0


def _frozen_runtime_missing() -> bool:
    """True when this is a frozen (PyInstaller onefile) process whose extraction
    directory has been deleted out from under it — e.g. by an external `/tmp`
    sweep or cleanup job racing a long-running daemon.

    This is a precise, local corruption check: it doesn't fire on ordinary
    network failures (server unreachable, 5xx, timeouts), only when the
    running binary's own unpacked runtime is gone. `Restart=always` in the
    systemd unit re-extracts a fresh copy on the next launch, so treating this
    as fatal is the fix — the alternative is looping forever against a runtime
    that can never recover on its own (see `http_post_signed`'s errno-2
    failures once bundled files like certifi's CA bundle vanish).
    """
    meipass = getattr(sys, "_MEIPASS", None)
    return bool(meipass) and not os.path.isdir(meipass)


def _pid_is_alive(pid: int) -> bool:
    """Return True if a process with `pid` is currently running."""
    from scripts.sidecar_pkg.runtime_cleanup import pid_is_alive

    return pid_is_alive(pid)


def _process_start_token(pid: int) -> str | None:
    """Start token of `pid` (see ``runtime_cleanup.process_start_token``)."""
    from scripts.sidecar_pkg.runtime_cleanup import process_start_token

    return process_start_token(pid)


def _pid_id_path(pid_path: Path) -> Path:
    """The companion of ``sidecar.pid`` holding the lock holder's start token."""
    return pid_path.with_name(pid_path.name + ".id")


def _unlink_quietly(path: Path) -> None:
    """Remove `path`, ignoring a missing file or any other OS error."""
    try:
        path.unlink()
    except OSError:
        # Best-effort cleanup: a lock file that is already gone, or one we
        # cannot remove, must not abort start-up or shutdown.
        pass


def _write_pid_id_file(pid_path: Path) -> None:
    """Record our PID and start token beside ``sidecar.pid``; best-effort.

    The file is ``"<pid>\n<token>\n"``. It names the PID it belongs to so a
    companion left behind by another lock holder is never matched against the
    wrong process. It is written to a temporary file and renamed into place, so a
    concurrent reader sees either the whole token or none of it; a truncated
    token would otherwise compare as different and break a live lock. Without a
    token (or on any I/O error) no companion is left, and the lock then behaves
    as it always has: a live PID holds it.
    """
    id_path = _pid_id_path(pid_path)
    pid = os.getpid()
    token = _sidecar_attr("_process_start_token")(pid)
    if not token:
        _unlink_quietly(id_path)
        return
    tmp_path = id_path.with_name(f"{id_path.name}.{pid}.tmp")
    try:
        _unlink_quietly(tmp_path)
        fd = os.open(str(tmp_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(f"{pid}\n{token}\n".encode())
        os.replace(tmp_path, id_path)
    except OSError:
        logging.debug("Could not write %s", id_path, exc_info=True)
        _unlink_quietly(tmp_path)
        _unlink_quietly(id_path)


def _pid_was_recycled(pid_path: Path, old_pid: int) -> tuple[bool, str]:
    """Whether the live `old_pid` provably is not the process that took the lock, and why.

    Every doubt (no companion, because an older sidecar wrote the lock; a
    companion for another PID; an unreadable token; an I/O error) answers False,
    which keeps the lock held: a false "recycled" would let two sidecars run.
    The reason tells a support log a real second sidecar from an unprovable stale lock.
    """
    try:
        lines = _pid_id_path(pid_path).read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return False, "no companion file (an older sidecar wrote the lock)"
    except (OSError, UnicodeDecodeError) as exc:
        return False, f"companion file unreadable ({type(exc).__name__})"
    if len(lines) != 2 or lines[0].strip() != str(old_pid):
        return False, "companion file does not describe this PID"
    recorded = lines[1].strip()
    if not recorded:
        return False, "companion file has no start token"
    current = _sidecar_attr("_process_start_token")(old_pid)
    if not current:
        return False, "start token of the running process is unreadable"
    if current == recorded:
        return False, "start token matches the lock holder"
    return True, "start token differs from the lock holder"


def write_pid_file() -> bool:
    """Write PID file atomically. Returns False if another sidecar holds it.

    Uses O_CREAT|O_EXCL to remove the TOCTOU between "check exists" and
    "write" — two daemons racing here used to be able to both claim the
    file because each saw it absent before either wrote.

    The create and the PID write are two steps, so a lock can be seen empty.
    A recently modified empty file is waited on and read again; it counts as
    corrupt only once it is older than ``_EMPTY_LOCK_GRACE_SECONDS``.
    """
    global _pid_file_path
    _pid_file_path = _sidecar_attr("get_pid_file_path")()

    pid_bytes = str(os.getpid()).encode("ascii")
    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY
    while True:
        try:
            fd = os.open(str(_pid_file_path), flags, 0o600)
        except FileExistsError:
            # Existing PID file — read it and decide whether it's stale.
            try:
                content = _pid_file_path.read_text().strip()
                # abs(): a timestamp far in the future must not hold the lock for good.
                if not content and (
                    abs(time.time() - _pid_file_path.stat().st_mtime) < _EMPTY_LOCK_GRACE_SECONDS
                ):
                    time.sleep(_EMPTY_LOCK_POLL_SECONDS)
                    continue
                old_pid = int(content)
            except FileNotFoundError:
                continue  # the holder removed it; try to create it again
            except (OSError, ValueError):
                # Corrupt file: remove and retry.
                try:
                    _pid_file_path.unlink()
                except OSError:
                    return False
                continue
            if old_pid == os.getpid():
                # Our own PID: a recycled PID or a re-exec that kept it. The pre-exec hook
                # normally removes the file first, so this is the belt-and-braces case.
                try:
                    _pid_file_path.write_bytes(pid_bytes)
                except OSError:
                    return False
                _write_pid_id_file(_pid_file_path)
                exit_diagnostics.warn_unclean_exit(old_pid)
                break
            if _sidecar_attr("_pid_is_alive")(old_pid):
                recycled, reason = _pid_was_recycled(_pid_file_path, old_pid)
                if not recycled:
                    logging.error(f"Sidecar already running (PID: {old_pid})")
                    logging.info(f"Sidecar lock held: {reason}")
                    return False
                logging.warning(
                    f"Reclaimed a stale sidecar lock: PID {old_pid} was recycled "
                    "by an unrelated process"
                )
            # Stale PID — unlink both files and retry exclusive create. A concurrent
            # starter that read the same stale lock may already have replaced it with
            # its own; re-read first so we never delete a lock we did not judge.
            try:
                if _pid_file_path.read_text().strip() != str(old_pid):
                    continue
            except FileNotFoundError:
                continue
            except OSError:
                return False
            try:
                _pid_file_path.unlink()
            except OSError:
                return False
            _unlink_quietly(_pid_id_path(_pid_file_path))
            exit_diagnostics.warn_unclean_exit(old_pid)
            continue
        else:
            with os.fdopen(fd, "wb") as f:
                f.write(pid_bytes)
            _write_pid_id_file(_pid_file_path)
            break

    # Cache hostname after initialization
    _sidecar_attr("get_hostname")()
    return True


def remove_pid_file() -> None:
    """Remove PID file on exit."""
    global _pid_file_path
    if _pid_file_path:
        # Companion first: a lock whose companion is gone still reads as held, while
        # a companion without its lock is ignored by the next start either way.
        _unlink_quietly(_pid_id_path(_pid_file_path))
    if _pid_file_path and _pid_file_path.exists():
        try:
            _pid_file_path.unlink()
        except Exception:
            # Best-effort cleanup; ignore if the PID file is already gone or unwritable.
            pass


def cleanup() -> None:
    """Cleanup on exit."""
    sidecar = _facade()
    sidecar._daemon_running = False
    remove_pid_file()
    # Clear credential cache on exit
    sidecar._windows_cred_cache = {}
    logging.info("Sidecar shutdown complete")


# --- Signal Handlers ---


def signal_handler(signum, frame):
    """Handle shutdown signals gracefully."""
    sig_name = signal.Signals(signum).name
    exit_diagnostics.log_exit(f"received {sig_name}")
    _facade()._daemon_running = False
    sys.exit(0)


def setup_signal_handlers() -> None:
    """Setup signal handlers for graceful shutdown.

    SIGHUP is ignored rather than treated as shutdown: a background
    sidecar whose launching terminal closes gets SIGHUP, and we don't
    want that to kill it. The config file watcher in sidecar_app/config.py
    handles live config reloads — there's no separate reload signal here.
    """
    signal.signal(signal.SIGTERM, signal_handler)
    signal.signal(signal.SIGINT, signal_handler)
    if hasattr(signal, "SIGHUP"):
        signal.signal(signal.SIGHUP, signal.SIG_IGN)


def _open_directory(path: Path) -> int:
    """Open a directory without following a symlink (Unix only)."""
    if not hasattr(os, "O_NOFOLLOW"):
        raise OSError("This platform cannot securely open queue directories")
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | os.O_NOFOLLOW
    fd = os.open(path, flags)
    if not stat.S_ISDIR(os.fstat(fd).st_mode):
        os.close(fd)
        raise OSError(f"Not a directory: {path}")
    return fd


def build_ssl_context(api_url: str, config: dict[str, Any] | None = None) -> ssl.SSLContext | None:
    """Resolve a TLS trust store for HTTPS pushes to the Runway server.

    Returns ``None`` for plaintext ``http://`` URLs (urllib needs no context).
    Honours the ``ca_bundle`` / ``tls_insecure`` config keys (and their
    ``RUNWAY_CA_BUNDLE`` / ``RUNWAY_INSECURE`` env equivalents); see
    ``scripts.sidecar_pkg.tls.build_context`` for the full resolution order. The
    frozen sidecar bundles ``certifi`` so a valid public cert verifies without a
    system CA store.
    """
    from scripts.sidecar_pkg.tls import build_context_from_config

    return build_context_from_config(api_url, config)


def health_check(api_url: str, timeout: int = 5, config: dict[str, Any] | None = None) -> bool:
    """Check if server is healthy before pushing."""
    try:
        req = request.Request(f"{api_url.rstrip('/')}/api/v1/system/health", method="GET")
        with server_http.urlopen(
            req, timeout=timeout, context=build_ssl_context(api_url, config)
        ) as resp:
            return resp.getcode() == 200
    except Exception:
        return False


def http_post_signed(
    url: str, data: dict[str, Any], api_key: str, config: dict[str, Any] | None = None
) -> tuple[bool, Any, int]:
    """POST data to URL with HMAC-SHA256 signature. Returns (success, data, code)."""
    from scripts.sidecar_pkg.source_protocol import device_credentials, filter_egress

    data = filter_egress(data, config=config if device_credentials(config, url) else None)
    timestamp = server_http.signing_timestamp()
    body = json.dumps(data, separators=(",", ":")).encode("utf-8")

    from scripts.sidecar_pkg.source_protocol import signed_headers

    headers = {
        "Content-Type": "application/json",
        **signed_headers(config, url, api_key, timestamp, "ingest", body),
    }

    req = request.Request(url, data=body, headers=headers, method="POST")
    try:
        with server_http.urlopen(req, timeout=15, context=build_ssl_context(url, config)) as resp:
            return True, json.loads(resp.read().decode("utf-8")), resp.getcode()
    except error.HTTPError as e:
        try:
            return False, json.loads(e.read().decode("utf-8")), e.code
        except Exception:
            return False, e.reason, e.code
    except Exception as e:
        return False, str(e), 0


def http_post_signed_with_retry(
    url: str,
    data: dict[str, Any],
    api_key: str,
    max_attempts: int = 3,
    backoff_seconds: int = 5,
    stop_event: threading.Event | None = None,
    config: dict[str, Any] | None = None,
) -> tuple[bool, Any, int]:
    """POST with exponential backoff retry.

    If *stop_event* is provided the inter-attempt sleep is interruptible: the
    function returns early with a failure result as soon as the event is set.
    """
    last_error = None
    last_code = 500

    for attempt in range(max_attempts):
        success, result, code = http_post_signed(url, data, api_key, config)

        if success:
            return True, result, code

        last_error = result
        last_code = code

        # Don't retry on client errors (4xx) except 429 (rate limit)
        if 400 <= code < 500 and code != 429:
            logging.error(f"HTTP {code}: {result} (no retry)")
            return False, result, code

        if attempt < max_attempts - 1:
            wait = backoff_seconds * (2**attempt)
            logging.warning(f"Attempt {attempt + 1} failed, retrying in {wait}s...")
            if stop_event is not None:
                if stop_event.wait(timeout=wait):
                    # Stop was requested during the backoff sleep
                    return False, last_error, last_code
            else:
                time.sleep(wait)

    return False, last_error, last_code


def human_delta(target_dt):
    """Format datetime as human-readable delta."""
    if not target_dt:
        return "—"
    now = datetime.datetime.now(datetime.UTC)
    if isinstance(target_dt, (int, float)):
        target_dt = datetime.datetime.fromtimestamp(target_dt, tz=datetime.UTC)
    if target_dt.tzinfo is None:
        target_dt = target_dt.replace(tzinfo=datetime.UTC)
    diff = target_dt - now
    seconds = int(diff.total_seconds())
    if seconds < 0:
        return "Just now"
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        return f"{seconds // 60}m"
    return f"{seconds // 3600}h {(seconds % 3600) // 60}m"
