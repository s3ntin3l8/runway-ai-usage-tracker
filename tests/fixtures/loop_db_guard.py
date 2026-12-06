"""Catch database work on the event loop thread.

A synchronous SQLAlchemy checkout on the thread that runs the event loop blocks every
other request until the query is done (and, with a capped pool, can wait for a
connection only the loop can release; see #1480). `install()` listens for pool
checkouts on every engine and records the ones that happen on a thread with a running
loop and have an application frame (`app/`) on the stack. Test code that touches its
own engine from an async test has no such frame, so it is not counted.

`RUNWAY_LOOP_DB_GUARD=report` writes each distinct call site to the file named by
`RUNWAY_LOOP_DB_GUARD_FILE` instead of failing, to measure what is left.
"""

from __future__ import annotations

import asyncio
import inspect
import os
import sys
import threading
from collections import Counter
from pathlib import Path

from sqlalchemy import event
from sqlalchemy.pool import Pool

ROOT = Path(__file__).resolve().parents[2]
APP = str(ROOT / "app") + os.sep

_violations: Counter[str] = Counter()
_lock = threading.Lock()
_installed = False


def _on_loop_thread() -> bool:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return False
    return True


def _call_site() -> str | None:
    """`file:line:function` of the coroutine that made the blocking call, then the leaf.

    The innermost coroutine frame in `app/` is the one that called synchronous code on the
    loop: its current line is the call to move off the loop (`asyncio.to_thread`).
    """
    leaf: str | None = None
    frame = sys._getframe(2)
    while frame is not None:
        code = frame.f_code
        filename = code.co_filename
        if filename.startswith(APP) and not filename.endswith("http_security.py"):
            rel = os.path.relpath(filename, ROOT)
            if leaf is None:
                leaf = f"{rel}:{code.co_name}"
            if code.co_flags & inspect.CO_COROUTINE:
                return f"{rel}:{frame.f_lineno}:{code.co_name} -> {leaf}"
        frame = frame.f_back
    return None if leaf is None else f"(no coroutine) {leaf}"


def _on_checkout(
    dbapi_connection: object, connection_record: object, connection_proxy: object
) -> None:
    if not _on_loop_thread():
        return
    site = _call_site()
    if site is not None:
        with _lock:
            _violations[site] += 1


def install() -> None:
    global _installed
    if not _installed:
        event.listen(Pool, "checkout", _on_checkout)
        _installed = True


def drain() -> dict[str, int]:
    """The violations since the last call, and forget them."""
    with _lock:
        found = dict(_violations)
        _violations.clear()
    return found


def report_file() -> Path | None:
    raw = os.environ.get("RUNWAY_LOOP_DB_GUARD_FILE")
    return Path(raw) if raw else None
