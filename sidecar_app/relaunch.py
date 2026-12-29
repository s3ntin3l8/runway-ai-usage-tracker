"""When a scheduled-task relaunch of the Windows tray sidecar must do nothing.

The task (``sidecar_app/win_task.py``) starts the sidecar with ``--relaunch``.
A tray Quit leaves a marker that keeps those launches away until a logon or
manual start, which carry no flag and clear it. A suppressed launch returns
before logging is set up; the desktop libraries ``__main__`` imports at module
scope are already loaded by then.
"""

import logging
import pathlib
from logging.handlers import BufferingHandler

_QUIT_MARKER = "quit.marker"

logger = logging.getLogger(__name__)


def _marker() -> pathlib.Path:
    from sidecar_app.config import get_sidecar_dir

    return get_sidecar_dir() / _QUIT_MARKER


def mark_quit() -> None:
    """Record that the user quit from the tray menu."""
    try:
        marker = _marker()
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.touch()
    except OSError:
        logger.warning("Could not record the quit; the sidecar may be relaunched", exc_info=True)


def clear_quit() -> None:
    """A logon or manual start: relaunching is wanted again."""
    try:
        _marker().unlink(missing_ok=True)
    except OSError:
        logger.warning("Could not clear the quit marker", exc_info=True)


def relaunch_suppressed() -> bool:
    """True when this scheduled launch must exit without starting the sidecar."""
    from scripts.sidecar_pkg.self_update import update_swap_in_progress
    from sidecar_app.autostart import relaunch_allowed

    return _marker().exists() or not relaunch_allowed() or update_swap_in_progress()


def acquire_lock_quietly(acquire, start_logging) -> bool:
    """Run *acquire* (``write_pid_file``), logging nothing unless it wins the lock.

    A refused lock stays silent. On success *start_logging* runs and then gets
    what *acquire* logged, such as the warning about an unclean previous exit.
    """
    root = logging.getLogger()
    held = BufferingHandler(100)
    root.addHandler(held)
    try:
        acquired = acquire()
    finally:
        root.removeHandler(held)
    if acquired:
        start_logging()
        for record in held.buffer:
            root.handle(record)
    return acquired
