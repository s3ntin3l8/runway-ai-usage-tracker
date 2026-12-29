"""The few Windows access-list calls the renewers need. No-ops elsewhere.

POSIX permissions are a mode, which the callers set themselves; on Windows ``chmod`` only
toggles the read-only flag, so a replaced file would take its folder's inherited access list.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

_DACL_SECURITY_INFORMATION = 0x4
# Protected (nothing inherited): full access for the file's owner and nobody else.
_OWNER_ONLY_SDDL = "D:P(A;;FA;;;OW)"


def _advapi32() -> Any:  # pragma: no cover - Windows
    import ctypes.wintypes

    wintypes = ctypes.wintypes

    lib = ctypes.WinDLL("advapi32", use_last_error=True)  # type: ignore[attr-defined,unused-ignore]
    lib.GetFileSecurityW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    ]
    lib.GetFileSecurityW.restype = wintypes.BOOL
    lib.SetFileSecurityW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_void_p]
    lib.SetFileSecurityW.restype = wintypes.BOOL
    lib.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.c_void_p,
    ]
    lib.ConvertStringSecurityDescriptorToSecurityDescriptorW.restype = wintypes.BOOL
    return lib


def _read_descriptor(path: Path) -> Any:  # pragma: no cover - Windows
    """The file's security descriptor (DACL only), or None if it cannot be read."""
    import ctypes.wintypes

    wintypes = ctypes.wintypes

    lib = _advapi32()
    needed = wintypes.DWORD(0)
    lib.GetFileSecurityW(str(path), _DACL_SECURITY_INFORMATION, None, 0, ctypes.byref(needed))
    if not needed.value:
        return None
    buffer = ctypes.create_string_buffer(needed.value)
    if not lib.GetFileSecurityW(
        str(path), _DACL_SECURITY_INFORMATION, buffer, needed, ctypes.byref(needed)
    ):
        return None
    return buffer


def copy_dacl(source: Path, dest: Path) -> bool:
    """Give *dest* the access list of *source*; False if that was not possible."""
    if sys.platform != "win32":
        return True
    descriptor = _read_descriptor(source)  # pragma: no cover - Windows
    if descriptor is None:  # pragma: no cover - Windows
        return False
    return bool(  # pragma: no cover - Windows
        _advapi32().SetFileSecurityW(str(dest), _DACL_SECURITY_INFORMATION, descriptor)
    )


def restrict_to_owner(path: Path) -> bool:
    """Let only the owner of *path* open it; False if that was not possible."""
    if sys.platform != "win32":
        return True
    import ctypes  # pragma: no cover - Windows

    lib = _advapi32()  # pragma: no cover - Windows
    descriptor = ctypes.c_void_p()  # pragma: no cover - Windows
    if not lib.ConvertStringSecurityDescriptorToSecurityDescriptorW(  # pragma: no cover - Windows
        _OWNER_ONLY_SDDL, 1, ctypes.byref(descriptor), None
    ):
        return False
    try:  # pragma: no cover - Windows
        return bool(lib.SetFileSecurityW(str(path), _DACL_SECURITY_INFORMATION, descriptor))
    finally:  # pragma: no cover - Windows
        local_free = ctypes.WinDLL("kernel32").LocalFree  # type: ignore[attr-defined,unused-ignore]
        local_free.argtypes = [ctypes.c_void_p]
        local_free(descriptor)


def dacl_sddl(path: Path) -> str | None:
    """The file's access list in SDDL form (Windows only; the tests compare these)."""
    if sys.platform != "win32":
        return None
    import ctypes.wintypes  # pragma: no cover - Windows

    wintypes = ctypes.wintypes  # pragma: no cover - Windows
    descriptor = _read_descriptor(path)  # pragma: no cover - Windows
    if descriptor is None:  # pragma: no cover - Windows
        return None
    lib = _advapi32()  # pragma: no cover - Windows
    convert = lib.ConvertSecurityDescriptorToStringSecurityDescriptorW  # pragma: no cover
    convert.argtypes = [  # pragma: no cover - Windows
        ctypes.c_void_p,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.LPWSTR),
        ctypes.c_void_p,
    ]
    text = wintypes.LPWSTR()  # pragma: no cover - Windows
    if not convert(  # pragma: no cover - Windows
        descriptor, 1, _DACL_SECURITY_INFORMATION, ctypes.byref(text), None
    ):
        return None
    value = text.value  # pragma: no cover - Windows
    local_free = ctypes.WinDLL("kernel32").LocalFree  # type: ignore[attr-defined,unused-ignore]
    local_free.argtypes = [ctypes.c_void_p]  # pragma: no cover - Windows
    local_free(text)  # pragma: no cover - Windows
    return value  # pragma: no cover - Windows
