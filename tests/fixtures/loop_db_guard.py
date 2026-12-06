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
    """`file:function <- caller` for the innermost app frames, or None if no app frame."""
    frames: list[str] = []
    frame = sys._getframe(2)
    while frame is not None:
        filename = frame.f_code.co_filename
        if filename.startswith(APP) and not filename.endswith("http_security.py"):
            frames.append(f"{os.path.relpath(filename, ROOT)}:{frame.f_code.co_name}")
        frame = frame.f_back
    if not frames:
        return None
    return " <- ".join(frames[:1] + frames[-1:]) if len(frames) > 1 else frames[0]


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
