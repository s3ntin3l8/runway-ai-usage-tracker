"""Catch database work on the event loop thread.

A synchronous SQLAlchemy statement on the thread that runs the event loop blocks every
other request until it is done (and a checkout can wait for a connection only the loop can
release; see #1480). `install()` listens for statements on every engine and records the ones
that run on a thread with a running loop and have an application coroutine on the stack. Test code that touches its
own engine from an async test has no such frame, so it is not counted.

`RUNWAY_LOOP_DB_GUARD=report` writes each distinct call site to the file named by
`RUNWAY_LOOP_DB_GUARD_FILE` instead of failing, to measure what is left.
"""

from __future__ import annotations

import asyncio
import inspect
import os
import re
import sys
import threading
from collections import Counter
from pathlib import Path

from sqlalchemy import event
from sqlalchemy.engine import Engine

ROOT = Path(__file__).resolve().parents[2]
APP = str(ROOT / "app") + os.sep

_violations: Counter[str] = Counter()
_lock = threading.Lock()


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
    # No coroutine frame: sync app code driven straight from test code, not from the server.
    return None


def _on_statement(*_args: object) -> None:
    if not _on_loop_thread():
        return
    site = _call_site()
    if site is not None:
        with _lock:
            _violations[site] += 1


def install() -> None:
    """Listen for statements, not pool checkouts: a session whose connection a thread checked
    out earlier runs its next statement without a new checkout."""
    if not event.contains(Engine, "before_cursor_execute", _on_statement):
        event.listen(Engine, "before_cursor_execute", _on_statement)


def drain() -> dict[str, int]:
    """The violations since the last call, and forget them."""
    with _lock:
        found = dict(_violations)
        _violations.clear()
    return found


def allowlist() -> set[str]:
    """`file:function` entries that may still query on the loop (see loop_db_allowlist.txt)."""
    path = Path(__file__).with_name("loop_db_allowlist.txt")
    return {
        line.strip()
        for line in path.read_text().splitlines()
        if line.strip() and not line.startswith("#")
    }


def is_allowed(site: str) -> bool:
    match = re.match(r"(app/[^:]+):\d+:(\S+) ->", site)
    return bool(match) and f"{match.group(1)}:{match.group(2)}" in allowlist()


def report_file() -> Path | None:
    raw = os.environ.get("RUNWAY_LOOP_DB_GUARD_FILE")
    return Path(raw) if raw else None
