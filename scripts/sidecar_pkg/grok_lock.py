"""The Grok CLI's lock on its login file, ``auth.json.lock``.

Grok takes an exclusive OS lock (``flock``; ``LockFileEx`` on Windows) on that file before it
exchanges the refresh token and records the holder in it as ``pid:epoch_seconds``. The sidecar
takes the same lock, so the two never spend one refresh token twice. The file is never deleted.
"""

from __future__ import annotations

import contextlib
import os
import sys
import time
from collections.abc import Iterator
from pathlib import Path

LOCK_WAIT_SECONDS = 5.0
_POLL_SECONDS = 0.1


class HeldLock:
    """A lock on *path* held through *fd*."""

    def __init__(self, fd: int, path: Path) -> None:
        self._fd = fd
        self._path = path

    def held(self) -> bool:
        """False once another process has removed or replaced the lock file under us."""
        if sys.platform == "win32":
            return True  # an open file cannot be removed or replaced there
        try:
            return os.path.samestat(os.fstat(self._fd), os.stat(self._path))
        except OSError:
            return False


def _try_lock(fd: int) -> bool:
    if sys.platform == "win32":  # pragma: no cover - Windows
        import ctypes.wintypes
        import msvcrt

        wintypes = ctypes.wintypes

        class Overlapped(ctypes.Structure):
            _fields_ = [
                ("Internal", ctypes.c_void_p),
                ("InternalHigh", ctypes.c_void_p),
                ("Offset", wintypes.DWORD),
                ("OffsetHigh", wintypes.DWORD),
                ("hEvent", wintypes.HANDLE),
            ]

        lock_file_ex = ctypes.WinDLL("kernel32", use_last_error=True).LockFileEx
        lock_file_ex.argtypes = [
            wintypes.HANDLE,
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.DWORD,
            ctypes.POINTER(Overlapped),
        ]
        lock_file_ex.restype = wintypes.BOOL
        # LOCKFILE_FAIL_IMMEDIATELY | LOCKFILE_EXCLUSIVE_LOCK over the whole file.
        overlapped = Overlapped()
        return bool(
            lock_file_ex(
                msvcrt.get_osfhandle(fd),
                0x1 | 0x2,
                0,
                0xFFFFFFFF,
                0xFFFFFFFF,
                ctypes.byref(overlapped),
            )
        )
    import fcntl

    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


def _acquire(path: Path, deadline: float) -> tuple[int, HeldLock] | None:
    while True:
        try:
            fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
        except OSError:
            return None
        lock = HeldLock(fd, path)
        acquired = False
        try:
            acquired = _try_lock(fd) and lock.held()
        finally:
            if not acquired:
                os.close(fd)
        if acquired:
            return fd, lock
        if time.monotonic() >= deadline:
            return None
        time.sleep(_POLL_SECONDS)


@contextlib.contextmanager
def grok_auth_lock(auth_path: Path) -> Iterator[HeldLock | None]:
    """Hold Grok's lock for *auth_path*; yields None if it stayed busy for ``LOCK_WAIT_SECONDS``."""
    acquired = _acquire(
        auth_path.with_name(auth_path.name + ".lock"), time.monotonic() + LOCK_WAIT_SECONDS
    )
    if acquired is None:
        yield None
        return
    fd, lock = acquired
    try:
        # Without a live holder recorded, Grok would read the previous process's pid. The lock
        # itself is what excludes, so a failed note changes nothing.
        with contextlib.suppress(OSError):
            os.ftruncate(fd, 0)
            os.lseek(fd, 0, os.SEEK_SET)
            os.write(fd, f"{os.getpid()}:{int(time.time())}".encode())
        yield lock
    finally:
        os.close(fd)  # closing releases the lock
