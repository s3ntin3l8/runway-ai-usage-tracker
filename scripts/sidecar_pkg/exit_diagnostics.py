"""Make the end of a sidecar process explainable from its own files.

``install()`` runs right after ``setup_logging()`` in both entry points (tray and
headless daemon): it enables ``faulthandler`` into ``faulthandler.log`` beside
the sidecar log, and routes uncaught exceptions of every thread into the log.
``log_exit()`` writes the one reason line of a deliberate exit, and
``warn_unclean_exit()`` reports a previous run that left its PID file behind.

Everything goes through ``logging``, so the redacting filter applies. The
faulthandler dump is written by C code and holds only stack frames.
"""

from __future__ import annotations

import faulthandler
import logging
import os
import re
import signal
import sys
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from types import TracebackType
from typing import Any

FAULT_LOG_NAME = "faulthandler.log"

_LOG_TIMESTAMP = re.compile(rb"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2},\d{3}")
_TAIL_BYTES = 64 * 1024


@dataclass
class _State:
    """What this process has to remember between the calls below."""

    # A raw descriptor, open for the life of the process: faulthandler writes to it.
    fault_fd: int | None = None
    last_seen: str | None = None
    exit_logged: bool = False


_state = _State()


def _last_log_timestamp(log_path: Path) -> str | None:
    """Timestamp of the newest line in the log, or in its first rotation."""
    for path in (log_path, log_path.with_name(log_path.name + ".1")):
        try:
            with path.open("rb") as f:
                f.seek(max(0, f.seek(0, os.SEEK_END) - _TAIL_BYTES))
                lines = f.read().splitlines()
        except OSError:
            continue
        for line in reversed(lines):
            if match := _LOG_TIMESTAMP.match(line):
                return match[0].decode("ascii")
    return None


def install(log_path: Path) -> None:
    """Install the crash hooks. Call before this run writes its first log line."""
    # Read now: once this run logs, the newest line is no longer the previous run's.
    _state.last_seen = _last_log_timestamp(log_path)
    _state.exit_logged = False
    sys.excepthook = _log_uncaught
    threading.excepthook = _log_uncaught_in_thread
    try:
        fault_path = log_path.with_name(FAULT_LOG_NAME)
        fd = os.open(str(fault_path), os.O_CREAT | os.O_APPEND | os.O_WRONLY, 0o600)
    except OSError:
        logging.warning("Could not enable faulthandler", exc_info=True)
        return
    try:
        faulthandler.enable(file=fd, all_threads=True)
    except (OSError, RuntimeError):
        os.close(fd)
        logging.warning("Could not enable faulthandler", exc_info=True)
        return
    if _state.fault_fd is not None:
        os.close(_state.fault_fd)
    _state.fault_fd = fd


def log_exit(reason: str, *, level: int = logging.INFO) -> None:
    """Log why the process is about to stop. Only the first reason is written."""
    if _state.exit_logged:
        return
    _state.exit_logged = True
    logging.log(level, "Sidecar exiting: %s", reason)


def exit_aborted() -> None:
    """The exit announced by ``log_exit`` did not happen; log the next one again."""
    _state.exit_logged = False


def log_fatal(exc: BaseException) -> None:
    """Log an exception that ends the process, with its traceback and reason line."""
    logging.critical("Uncaught exception", exc_info=(type(exc), exc, exc.__traceback__))
    log_exit(f"fatal error ({type(exc).__name__})", level=logging.CRITICAL)


def _log_uncaught(
    exc_type: type[BaseException], exc: BaseException, tb: TracebackType | None
) -> None:
    if issubclass(exc_type, KeyboardInterrupt):
        log_exit("keyboard interrupt")
        return
    log_fatal(exc.with_traceback(tb))


def _log_uncaught_in_thread(args: threading.ExceptHookArgs) -> None:
    if issubclass(args.exc_type, SystemExit):
        return  # the default hook ignores it too
    name = args.thread.name if args.thread else "unknown"
    logging.error(
        "Uncaught exception in thread %s",
        name,
        exc_info=(args.exc_type, args.exc_value or args.exc_type(), args.exc_traceback),
    )


def warn_unclean_exit(old_pid: int) -> None:
    """A stale PID file was found: the run that wrote it never cleaned up."""
    logging.warning(
        "The previous sidecar run (PID %d) did not exit cleanly; last seen in the log at %s",
        old_pid,
        _state.last_seen or "an unknown time",
    )


def watch_termination_signals(on_exit: Callable[[], None]) -> None:
    """Log and clean up when the tray is terminated by a signal (POSIX only).

    A plain Python handler runs only when the main thread executes bytecode, and
    the tray's main thread sits in a native run loop: SIGTERM would be swallowed.
    The interpreter's C handler writes the signal number to the wakeup pipe
    immediately, so a watcher thread can act on it. Must run on the main thread.
    """
    # sys.platform, not os.name: mypy narrows on it, and Windows has no SIGHUP.
    if sys.platform == "win32":
        return
    if sys.platform == "darwin":
        _watch_app_termination(on_exit)
    watched = [
        signum
        for signum in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)
        # An ignored signal (nohup) stays ignored.
        if signal.getsignal(signum) != signal.SIG_IGN
    ]
    read_fd, write_fd = os.pipe()
    os.set_blocking(write_fd, False)
    signal.set_wakeup_fd(write_fd)
    for signum in watched:
        signal.signal(signum, _ignore_in_main_thread)
    threading.Thread(
        target=_exit_on_signal,
        args=(read_fd, frozenset(watched), on_exit),
        name="runway-signals",
        daemon=True,
    ).start()


def _watch_app_termination(on_exit: Callable[[], None]) -> None:
    """Cover AppKit's ``terminate:``, which ends the process without running atexit.

    macOS takes that route for a logout or a Quit event, and pystray does for
    Ctrl-C (it replaces the SIGINT handler while its run loop is up).
    """
    try:
        from Foundation import NSNotificationCenter
    except ImportError:
        return

    def will_terminate(_notification: Any) -> None:
        log_exit("macOS terminated the application (logout, Quit event or Ctrl-C)")
        on_exit()

    NSNotificationCenter.defaultCenter().addObserverForName_object_queue_usingBlock_(
        "NSApplicationWillTerminateNotification", None, None, will_terminate
    )


def _ignore_in_main_thread(signum: int, frame: Any) -> None:
    """The watcher thread does the work; this only replaces the default action."""


def _exit_on_signal(read_fd: int, watched: frozenset[int], on_exit: Callable[[], None]) -> None:
    while data := os.read(read_fd, 1):
        signum = data[0]
        if signum not in watched:
            continue
        log_exit(f"received {signal.Signals(signum).name}")
        try:
            on_exit()
        finally:
            logging.shutdown()
            os._exit(0)
