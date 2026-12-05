"""Reclaim temp state a frozen sidecar leaves behind when it is killed or re-exec'd.

A PyInstaller onefile build unpacks itself into ``<tmp>/_MEI*`` and its parent
bootloader removes that directory when the Python child exits. That never happens
after a SIGKILL / OOM / power loss, and a self-update ``execve`` leaves the *old*
runtime behind too (its parent bootloader keeps waiting on the re-exec'd image).
Everything here is best-effort and must never stop the sidecar from starting.
"""

from __future__ import annotations

import logging
import os
import pathlib
import shutil
import sys
import tempfile
import time
from typing import Any

logger = logging.getLogger(__name__)

# Set by the relaunching image (see ``self_update._fresh_runtime_env``): the runtime dir
# it is abandoning, so the new image can delete it.
RETIRED_ENV = "RUNWAY_RETIRED_MEIPASS"
# Written into our own runtime dir so a later sweep can tell a Runway runtime (and its
# owner) from some other PyInstaller app's ``_MEI*`` directory.
OWNER_MARKER = ".runway-owner"
_MEI_PREFIX = "_MEI"
_UPDATE_DIR_PREFIX = "runway-update-"
# A live update downloads + extracts in seconds; anything this old was orphaned.
_UPDATE_DIR_MAX_AGE_S = 3600


def windows_pid_is_alive(pid: int) -> bool:
    """Return True if a Windows process with `pid` is currently running.

    OpenProcess alone cannot prove "running": a process that exited while a
    handle to it is still open (the PyInstaller onefile bootloader, the update
    helper, a console host) keeps its kernel object alive and its PID openable,
    so the probe would call a dead sidecar alive and the single-instance lock
    would never break. Waiting on the process object settles it: the object is
    signalled (WAIT_OBJECT_0) only after the process has terminated.

    Callers must be on Windows: this reaches into kernel32 directly.
    """
    import ctypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
    kernel32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
    kernel32.OpenProcess.restype = ctypes.c_void_p
    kernel32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    kernel32.WaitForSingleObject.restype = ctypes.c_uint32
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    kernel32.CloseHandle.restype = ctypes.c_int

    handle = kernel32.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
    if not handle:
        # ERROR_INVALID_PARAMETER (87) proves the PID never existed. Any other
        # failure (e.g. ACCESS_DENIED on another user's process) is unknown, so
        # treat it as alive rather than clobbering another user's sidecar.
        return ctypes.get_last_error() != 87
    try:
        return kernel32.WaitForSingleObject(handle, 0) != 0  # WAIT_OBJECT_0 proves exit
    finally:
        kernel32.CloseHandle(handle)


def pid_is_alive(pid: int) -> bool:
    """Return True if a process with `pid` is currently running."""
    if sys.platform == "win32":
        return windows_pid_is_alive(pid)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        # Process exists but we don't own it; treat as alive so we don't
        # clobber another user's sidecar.
        return True
    except OSError:
        return False
    return True


def _linux_start_token(pid: int) -> str | None:
    """``"<boot_id>:<starttime>"``: clock ticks since boot, never wall time."""
    boot_id = pathlib.Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    stat = pathlib.Path(f"/proc/{pid}/stat").read_text()
    # The command name (field 2) is wrapped in parentheses and may itself contain
    # spaces or parentheses, so split after the *last* ``)``. What follows starts
    # at field 3 (state); starttime is field 22.
    _comm, sep, rest = stat.rpartition(")")
    fields = rest.split()
    if not boot_id or not sep or len(fields) < 20:
        return None
    starttime = fields[19]
    if not starttime.isdigit():
        return None
    return f"{boot_id}:{starttime}"


# ``kp_proc.p_starttime`` (a struct timeval: int64 tv_sec, int32 tv_usec) sits at
# offset 0 of ``struct kinfo_proc``, in the ``p_un`` union. The struct's full size is
# asked of the kernel rather than hardcoded, so a layout change cannot break the read.
_DARWIN_STARTTIME_FORMAT = "=qi"
_DARWIN_CTL_KERN = 1
_DARWIN_KERN_PROC = 14
_DARWIN_KERN_PROC_PID = 1


def _darwin_libc() -> object:
    import ctypes
    import ctypes.util

    return ctypes.CDLL(ctypes.util.find_library("c"), use_errno=True)


def _parse_darwin_kinfo(raw: bytes) -> str | None:
    """``"tv_sec.tv_usec"`` of ``kp_proc.p_starttime``, set once at process start."""
    import struct

    if len(raw) < struct.calcsize(_DARWIN_STARTTIME_FORMAT):
        return None
    tv_sec, tv_usec = struct.unpack_from(_DARWIN_STARTTIME_FORMAT, raw, 0)
    if tv_sec <= 0 or not 0 <= tv_usec < 1_000_000:
        return None
    return f"{tv_sec}.{tv_usec:06d}"


def _darwin_start_token(pid: int) -> str | None:
    import ctypes

    libc: Any = _darwin_libc()
    libc.sysctl.argtypes = [
        ctypes.POINTER(ctypes.c_int),
        ctypes.c_uint,
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_size_t),
        ctypes.c_void_p,
        ctypes.c_size_t,
    ]
    libc.sysctl.restype = ctypes.c_int
    mib = (ctypes.c_int * 4)(_DARWIN_CTL_KERN, _DARWIN_KERN_PROC, _DARWIN_KERN_PROC_PID, pid)
    # Two calls, as documented: the first learns sizeof(struct kinfo_proc), the second reads.
    size = ctypes.c_size_t(0)
    if libc.sysctl(mib, 4, None, ctypes.byref(size), None, 0) != 0 or not size.value:
        return None
    buf = ctypes.create_string_buffer(size.value)
    if libc.sysctl(mib, 4, buf, ctypes.byref(size), None, 0) != 0:
        return None
    # A PID that does not exist succeeds with size 0.
    return _parse_darwin_kinfo(buf.raw[: size.value])


def _windows_start_token(pid: int) -> str | None:
    """The process creation FILETIME as an integer, fixed when the process starts."""
    import ctypes

    class FILETIME(ctypes.Structure):
        _fields_ = [("dwLowDateTime", ctypes.c_uint32), ("dwHighDateTime", ctypes.c_uint32)]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
    kernel32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
    kernel32.OpenProcess.restype = ctypes.c_void_p
    kernel32.GetProcessTimes.argtypes = [ctypes.c_void_p] + [ctypes.POINTER(FILETIME)] * 4
    kernel32.GetProcessTimes.restype = ctypes.c_int
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    kernel32.CloseHandle.restype = ctypes.c_int

    handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return None
    try:
        creation, exit_, kernel, user = FILETIME(), FILETIME(), FILETIME(), FILETIME()
        ok = kernel32.GetProcessTimes(
            handle,
            ctypes.byref(creation),
            ctypes.byref(exit_),
            ctypes.byref(kernel),
            ctypes.byref(user),
        )
        if not ok:
            return None
        value = (int(creation.dwHighDateTime) << 32) | int(creation.dwLowDateTime)
        return str(value) if value > 0 else None
    finally:
        kernel32.CloseHandle(handle)


def process_start_token(pid: int) -> str | None:
    """A token naming *this incarnation* of ``pid``, or None when it cannot be read.

    Two processes that share a PID (one exited, the PID was recycled) get different
    tokens; one process gets the same token on every call, including across a
    self-update ``execve``. No reader depends on the wall clock, so an NTP step
    cannot make a live process look recycled.
    """
    try:
        if sys.platform == "win32":
            return _windows_start_token(pid)
        if sys.platform == "darwin":
            return _darwin_start_token(pid)
        if sys.platform.startswith("linux"):
            return _linux_start_token(pid)
    except Exception:
        logger.debug("Could not read the start token of PID %s", pid, exc_info=True)
    return None


def own_runtime_dir() -> pathlib.Path | None:
    """This process's onefile runtime dir, or None when not a onefile build.

    The ``_MEI`` prefix check also excludes macOS ``.app`` onedir bundles, whose
    ``_MEIPASS`` points inside the bundle and must never be touched.
    """
    meipass = getattr(sys, "_MEIPASS", None)
    if not getattr(sys, "frozen", False) or not meipass:
        return None
    path = pathlib.Path(meipass)
    return path if path.name.startswith(_MEI_PREFIX) else None


def dir_size(path: pathlib.Path) -> int:
    total = 0
    for root, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += os.lstat(os.path.join(root, name)).st_size
            except OSError:
                continue
    return total


def _remove(path: pathlib.Path) -> int:
    """Delete ``path`` (best-effort) and return the bytes it held."""
    freed = dir_size(path) if path.is_dir() and not path.is_symlink() else 0
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path, ignore_errors=True)
    else:
        try:
            path.unlink()
        except OSError:
            return 0
    return freed if not path.exists() else 0


def claim_runtime_dir() -> None:
    """Mark our runtime dir with our PID so a later sweep knows it is ours and in use."""
    runtime = own_runtime_dir()
    if runtime is None:
        return
    try:
        (runtime / OWNER_MARKER).write_text(str(os.getpid()))
    except OSError:
        logger.debug("Could not mark runtime dir %s", runtime, exc_info=True)


def release_retired_runtime() -> int:
    """Delete the runtime dir a self-update re-exec handed over; return bytes freed.

    Always pops ``RUNWAY_RETIRED_MEIPASS`` so it never reaches a child process. Only a
    sibling ``_MEI*`` directory of our own runtime is ever deleted. The retired image's
    parent bootloader later logs a harmless "Failed to remove temporary directory" once.
    """
    raw = os.environ.pop(RETIRED_ENV, None)
    runtime = own_runtime_dir()
    if not raw or runtime is None:
        return 0
    target = pathlib.Path(raw)
    if (
        not target.is_absolute()
        or not target.name.startswith(_MEI_PREFIX)
        or target.is_symlink()
        or not target.is_dir()
        or target.parent.resolve() != runtime.parent.resolve()
        or target.resolve() == runtime.resolve()
    ):
        logger.debug("Ignoring retired runtime %s", raw)
        return 0
    return _remove(target)


def sweep_stale_runtime_dirs() -> int:
    """Delete ``_MEI*`` siblings whose recorded owner PID is dead; return bytes freed.

    Dirs without our marker (other PyInstaller apps, or leftovers from builds that
    predate the marker) are never touched. A reused PID only skips a delete.
    """
    runtime = own_runtime_dir()
    if runtime is None:
        return 0
    freed = 0
    try:
        siblings = list(runtime.parent.iterdir())
    except OSError:
        return 0
    for entry in siblings:
        if not entry.name.startswith(_MEI_PREFIX) or entry == runtime:
            continue
        try:
            if entry.is_symlink() or not entry.is_dir():
                continue
            owner = int((entry / OWNER_MARKER).read_text().strip())
        except (OSError, ValueError):
            continue
        if not pid_is_alive(owner):
            freed += _remove(entry)
    return freed


def sweep_stale_update_dirs(now: float | None = None) -> int:
    """Delete ``runway-update-*`` download dirs orphaned by a kill mid-update."""
    cutoff = (time.time() if now is None else now) - _UPDATE_DIR_MAX_AGE_S
    freed = 0
    try:
        entries = list(pathlib.Path(tempfile.gettempdir()).glob(_UPDATE_DIR_PREFIX + "*"))
    except OSError:
        return 0
    for entry in entries:
        try:
            st = entry.lstat()
            if not entry.is_dir() or entry.is_symlink() or st.st_mtime > cutoff:
                continue
            if hasattr(os, "getuid") and st.st_uid != os.getuid():
                continue
        except OSError:
            continue
        freed += _remove(entry)
    return freed


def startup_cleanup() -> None:
    """Claim our runtime dir, then reclaim the temp dirs dead builds left behind.

    A rollback stranded mid-swap is recovered by ``self_update.recover_stranded_rollback``
    (it needs the install paths, and ``self_update`` already imports this module).
    """
    freed = 0
    claim_runtime_dir()
    for step in (sweep_stale_runtime_dirs, sweep_stale_update_dirs):
        try:
            freed += step()
        except Exception:
            logger.debug("Startup cleanup step %s failed", step.__name__, exc_info=True)
    if freed:
        logger.info("Reclaimed %.1f MB of stale sidecar temp files", freed / 1_000_000)
