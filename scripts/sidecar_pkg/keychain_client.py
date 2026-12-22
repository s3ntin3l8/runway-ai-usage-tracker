"""Serialized, bounded private-pipe transport for noninteractive macOS Keychain IO."""

from __future__ import annotations

import atexit
import contextlib
import logging
import os
import plistlib
import selectors
import struct
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from scripts.sidecar_pkg.keychain_protocol import (
    MAX_FRAME,
    OPERATIONS,
    TIMEOUT,
    KeychainError,
    encode_frame,
)

BLOCK_REASONS: frozenset[str] = frozenset({"denied", "timed_out", "unavailable"})
logger = logging.getLogger(__name__)
# Longest a call blocked on a worker pipe goes without noticing close().
_CANCEL_POLL_INTERVAL = 0.1


def native_helper_path() -> Path:
    """Fixed bundled/source path; never search PATH for the credential reader."""
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS) / "keychain_helper" / "kc_helper"
    return Path(__file__).resolve().parents[2] / "sidecar_app/keychain_helper/bin/kc_helper"


def _python_worker_command() -> list[str]:
    return (
        [sys.executable, "--runway-keychain-worker"]
        if getattr(sys, "frozen", False)
        else [sys.executable, str(Path(__file__).with_name("keychain_worker.py").resolve())]
    )


# Access groups scope a block: a reader that is denied suppresses only its own
# group. Readers and the clear after a successful authorize both take the names
# from here (see ``source_settings._source_groups``) so they cannot drift.
CLAUDE_CODE_GROUP = "claude-code"
# Renewal writes and recovery records route to ``self._renewal`` (the ad-hoc
# signed Python worker), not ``kc_helper``. Keep its suppression separate so a
# renewal denial after an app update never blocks read-only ``kc_helper`` calls
# and a read-only Authorize never clears renewal suppression.
CLAUDE_CODE_RENEWAL_GROUP = "claude-code-renewal"
GITHUB_CLI_GROUP = "github-cli"


_STORAGE_PREFIX = "storage:"


def storage_group(service: str) -> str:
    """Group of the browser and Claude Desktop storage-key reads."""
    return _STORAGE_PREFIX + service


def storage_group_service(group: str) -> str | None:
    """Inverse of ``storage_group``; ``None`` for any other kind of group."""
    if not group.startswith(_STORAGE_PREFIX):
        return None
    return group.removeprefix(_STORAGE_PREFIX)


def registry_group(service: str) -> str:
    """Group of the reads driven by a generic ``keychain`` registry rule."""
    return "registry:" + service


class KeychainClient:
    def __init__(self, *, command: list[str] | None = None, timeout: float = TIMEOUT) -> None:
        native = command is None and sys.platform == "darwin"
        self._command = command or (
            [str(native_helper_path())] if native else _python_worker_command()
        )
        # Renewal writes and their recovery records deliberately retain the old identity.
        self._renewal = (
            KeychainClient(command=_python_worker_command(), timeout=timeout) if native else None
        )
        self._renewal_references: set[bytes] = set()
        self._timeout = timeout
        self._request_lock = threading.RLock()
        self._state_lock = threading.Lock()
        self._blocked: dict[str, str] = {}
        self._process: subprocess.Popen[bytes] | None = None
        self._in_use: subprocess.Popen[bytes] | None = None
        if self._renewal is not None:
            self._renewal._blocked = self._blocked
            self._renewal._state_lock = self._state_lock
        self._closed = False
        self._generation = 0

    def access_blocked(self, group: str) -> bool:
        with self._state_lock:
            return group in self._blocked

    def access_block_reason(self, group: str) -> str | None:
        with self._state_lock:
            return self._blocked.get(group)

    def block_access(self, group: str, reason: str = "unavailable") -> None:
        normalized = reason if reason in BLOCK_REASONS else "unavailable"
        with self._state_lock:
            previous = self._blocked.get(group)
            self._blocked[group] = normalized
        if previous != normalized:
            logger.warning("Keychain access blocked (%s): %s", group, normalized)

    def clear_access(self, group: str) -> None:
        """Called only after an explicit local setup verified fresh worker access."""
        with self._state_lock:
            self._blocked.pop(group, None)

    @staticmethod
    def _close_streams(process: subprocess.Popen[bytes]) -> None:
        for stream in (process.stdin, process.stdout):
            if stream is not None:
                with contextlib.suppress(OSError):
                    stream.close()

    @classmethod
    def _reap(cls, process: subprocess.Popen[bytes], *, close_streams: bool = True) -> None:
        with contextlib.suppress(OSError):
            process.terminate()
        try:
            process.wait(timeout=0.5)
        except subprocess.TimeoutExpired:
            with contextlib.suppress(OSError):
                process.kill()
            process.wait(timeout=0.5)
        if close_streams:
            cls._close_streams(process)

    def _retire(self, process: subprocess.Popen[bytes]) -> None:
        with self._state_lock:
            if self._process is not process:
                return  # Another thread already owns teardown.
            self._process = None
            owner_active = self._in_use is process
        self._reap(process, close_streams=not owner_active)

    def close(self) -> None:
        with self._state_lock:
            self._closed = True
            self._generation += 1
            process = self._process
            self._process = None
            owner_active = process is not None and self._in_use is process
        if process is not None:
            self._reap(process, close_streams=not owner_active)
        if self._renewal is not None:
            self._renewal.close()

    def reopen(self) -> None:
        """Resume a stopped daemon without clearing any permission suppression."""
        with self._state_lock:
            self._closed = False
        if self._renewal is not None:
            self._renewal.reopen()

    def _cancelled(self, generation: int) -> bool:
        with self._state_lock:
            return self._closed or generation != self._generation

    def _start(self) -> subprocess.Popen[bytes]:
        with self._state_lock:
            if self._closed:
                raise KeychainError("unavailable")
            if self._process is None:
                process = subprocess.Popen(
                    self._command,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    bufsize=0,
                    close_fds=True,
                )
                try:
                    assert process.stdin is not None and process.stdout is not None
                    os.set_blocking(process.stdin.fileno(), False)
                    os.set_blocking(process.stdout.fileno(), False)
                except BaseException:
                    self._reap(process)
                    raise
                self._process = process
            # Mark the process in use before releasing _state_lock so a
            # concurrent close() kills the child to wake select() but leaves
            # stdin/stdout open until this call finishes. Otherwise the OS can
            # close and reuse the raw fd numbers before _read/_write registers
            # them in a selector, stalling the call until its deadline.
            self._in_use = self._process
            return self._process

    def _ready(self, fd: int, event: int, deadline: float, generation: int) -> None:
        if self._cancelled(generation):
            raise KeychainError("cancelled")
        with selectors.DefaultSelector() as selector:
            selector.register(fd, event)
            while True:
                left = deadline - time.monotonic()
                if left <= 0:
                    raise KeychainError("timed_out")
                # Sleep in short slices rather than until the deadline: close()
                # kills the worker and relies on the pipe's EOF/HUP to wake us,
                # but that never arrives while anything else (a grandchild the
                # worker spawned, a fork racing with Popen) still holds the
                # other end open. Re-checking the generation bounds the cancel
                # latency without depending on that wake-up.
                if selector.select(min(left, _CANCEL_POLL_INTERVAL)):
                    return
                if self._cancelled(generation):
                    raise KeychainError("cancelled")

    def _write(self, fd: int, data: bytes, deadline: float, generation: int) -> None:
        view = memoryview(data)
        while view:
            self._ready(fd, selectors.EVENT_WRITE, deadline, generation)
            try:
                count = os.write(fd, view)
            except BlockingIOError:
                continue
            if count <= 0:
                raise KeychainError("unavailable")
            view = view[count:]

    def _read(self, fd: int, size: int, deadline: float, generation: int) -> bytes:
        data = bytearray()
        while len(data) < size:
            self._ready(fd, selectors.EVENT_READ, deadline, generation)
            try:
                chunk = os.read(fd, size - len(data))
            except BlockingIOError:
                continue
            if not chunk:
                raise KeychainError("unavailable")
            data.extend(chunk)
        return bytes(data)

    def routes_to_renewal(self, operation: str, query: dict[str, Any]) -> bool:
        """Whether this request dispatches to the ad-hoc signed renewal worker."""
        return self._renewal is not None and (
            operation != "copy"
            or query.get("service") == "Runway Claude Code renewal"
            or (
                isinstance(query.get("persistent"), bytes)
                and query["persistent"] in self._renewal_references
            )
        )

    def call(
        self,
        operation: str,
        query: dict[str, Any],
        values: dict[str, Any],
        *,
        group: str,
        allowed: Callable[[], bool] | None = None,
    ) -> Any:
        with self._state_lock:
            if self._closed:
                raise KeychainError("cancelled")
            generation = self._generation
        deadline = time.monotonic() + self._timeout
        if not self._request_lock.acquire(timeout=max(0, deadline - time.monotonic())):
            raise KeychainError("timed_out")
        process = None
        effective_group = group
        try:
            if self._cancelled(generation):
                raise KeychainError("cancelled")
            is_renewal = self.routes_to_renewal(operation, query)
            effective_group = CLAUDE_CODE_RENEWAL_GROUP if is_renewal else group
            with self._state_lock:
                reason = self._blocked.get(effective_group)
            if reason:
                raise KeychainError(reason)
            if operation not in OPERATIONS:
                raise KeychainError("unavailable")
            frame = encode_frame({"operation": operation, "query": query, "values": values})
            # The caller may have waited behind another operation: check just before dispatch.
            if (allowed is not None and allowed() is not True) or (
                operation != "copy" and allowed is None
            ):
                raise KeychainError("permission disabled")
            if is_renewal:
                assert self._renewal is not None
                self._renewal._timeout = max(0, deadline - time.monotonic())
                result = self._renewal.call(
                    operation, query, values, group=effective_group, allowed=allowed
                )
                if operation == "copy" and isinstance(result, list):
                    self._renewal_references.update(
                        item["persistent"]
                        for item in result
                        if isinstance(item, dict) and isinstance(item.get("persistent"), bytes)
                    )
                return result
            process = self._start()
            assert process.stdin is not None and process.stdout is not None
            if operation != "copy" and (allowed is None or allowed() is not True):
                raise KeychainError("permission disabled")
            self._write(process.stdin.fileno(), frame, deadline, generation)
            size = struct.unpack(
                ">I", self._read(process.stdout.fileno(), 4, deadline, generation)
            )[0]
            if not 0 < size <= MAX_FRAME:
                raise KeychainError("unavailable")
            response = plistlib.loads(
                self._read(process.stdout.fileno(), size, deadline, generation)
            )
            if not isinstance(response, dict) or set(response) not in (
                {"result"},
                {"error"},
                set(),
            ):
                raise KeychainError("unavailable")
            if "error" in response:
                reason = response["error"]
                raise KeychainError(
                    reason
                    if reason in {"denied", "missing", "failed", "policy unavailable"}
                    else "unavailable"
                )
            if allowed is not None and allowed() is not True:
                raise KeychainError("permission disabled")
            return response.get("result")
        except (OSError, ValueError, TypeError, plistlib.InvalidFileException):
            if self._cancelled(generation):
                raise KeychainError("cancelled") from None
            self.block_access(effective_group, "unavailable")
            if process is not None:
                self._retire(process)
            raise KeychainError("unavailable") from None
        except KeychainError as exc:
            if exc.reason in {"denied", "timed_out", "unavailable"}:
                if self._cancelled(generation):
                    raise KeychainError("cancelled") from None
                self.block_access(effective_group, exc.reason)
                if process is not None:
                    self._retire(process)
            raise
        finally:
            if process is not None:
                with self._state_lock:
                    if self._in_use is process:
                        self._in_use = None
                    detached = self._process is not process
                if detached:
                    self._close_streams(process)
            self._request_lock.release()


_CLIENT: KeychainClient | None = None
_CLIENT_LOCK = threading.Lock()


def get_keychain_client() -> KeychainClient:
    global _CLIENT
    with _CLIENT_LOCK:
        if _CLIENT is None:
            _CLIENT = KeychainClient()
        return _CLIENT


def close_keychain_client() -> None:
    with _CLIENT_LOCK:
        client = _CLIENT
    if client is not None:
        client.close()


def reopen_keychain_client() -> None:
    with _CLIENT_LOCK:
        client = _CLIENT
    if client is not None:
        client.reopen()


atexit.register(close_keychain_client)


def access_groups_blocked(groups: list[str]) -> bool:
    """Inspect suppression without creating a client or dispatching credential IO."""
    client = _CLIENT
    return client is not None and any(client.access_blocked(group) for group in groups)


def access_groups_block_reason(groups: list[str]) -> str | None:
    """Return the fixed block reason for the first suppressed group, if any."""
    client = _CLIENT
    if client is None:
        return None
    for group in groups:
        reason = client.access_block_reason(group)
        if reason is not None:
            return reason
    return None
