"""Stage a POSIX update beside the install, so the swap is only renames.

A download usually sits on another filesystem than the install (a tmpfs
``/tmp``), where "moving" it copies the bytes. That copy goes to a sibling of
the install path, never the install path itself: a kill or power loss during it
then leaves the old build whole.
"""

from __future__ import annotations

import errno
import logging
import os
import pathlib
import shutil
import sys
from collections.abc import Callable

logger = logging.getLogger(__name__)

# Followed by the writer's PID, so a start can tell a dead build's leftover from a live copy.
_STAGING_SUFFIX = ".staging-"


def _remove(path: pathlib.Path) -> None:
    try:
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        else:
            path.unlink(missing_ok=True)
    except OSError:
        logger.warning("Could not remove the staged update %s", path, exc_info=True)


def remove_leftovers(
    install: pathlib.Path, writer_alive: Callable[[int], bool] | None = None
) -> None:
    """Delete staging siblings of *install*.

    With *writer_alive*, keep those another running process is still copying
    into. Without it (the caller holds the update lock), delete every one.
    """
    prefix = install.name + _STAGING_SUFFIX
    try:
        siblings = [p for p in install.parent.iterdir() if p.name.startswith(prefix)]
    except OSError:
        return
    for path in siblings:
        owner = path.name[len(prefix) :]
        if not owner.isdigit():
            continue
        pid = int(owner)
        # Our own PID on a leftover is a recycled one: startup precedes any update.
        if writer_alive is not None and pid != os.getpid() and writer_alive(pid):
            continue
        _remove(path)


def _set_owner_only(build: pathlib.Path, install: pathlib.Path) -> None:
    """Make *build* launchable, owner-only: it is re-exec'd as the user that runs it."""
    if build.is_file():
        os.chmod(build, 0o700)
    elif sys.platform == "darwin" and install.suffix == ".app":
        # A bundle is a directory, and the archive's own permissions can be lost
        # (see _extract): chmod every entry point, nested helpers included.
        macos_dir = build / "Contents" / "MacOS"
        if macos_dir.is_dir():
            for entry in macos_dir.rglob("*"):
                if entry.is_file():
                    os.chmod(entry, 0o700)


def _fsync_file(path: pathlib.Path) -> None:
    # Windows (where only the tests run this) refuses to fsync a read-only descriptor.
    fd = os.open(path, os.O_RDWR if os.name == "nt" else os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def fsync_dir(path: pathlib.Path) -> None:
    """Flush a directory's entries, where the platform and filesystem allow it."""
    try:
        fd = os.open(path, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    except OSError:
        logger.debug("Could not fsync directory %s", path, exc_info=True)


def _fsync_tree(build: pathlib.Path) -> None:
    if not build.is_dir():
        _fsync_file(build)
        return
    for root, _dirs, files in os.walk(build):
        for name in files:
            path = pathlib.Path(root) / name
            if not path.is_symlink():
                _fsync_file(path)
        fsync_dir(pathlib.Path(root))


def stage_beside(incoming: pathlib.Path, install: pathlib.Path) -> pathlib.Path:
    """Return a complete, durable copy of *incoming* that one rename puts at *install*.

    A build already beside the install (a rollback's backup) stays where it is:
    it may be the only copy, and leftovers under the staging name get deleted.
    """
    if incoming.parent == install.parent:
        _set_owner_only(incoming, install)
        _fsync_tree(incoming)
        return incoming

    staged = install.with_name(f"{install.name}{_STAGING_SUFFIX}{os.getpid()}")
    remove_leftovers(install)
    try:
        try:
            os.rename(incoming, staged)
        except OSError as exc:
            if exc.errno != errno.EXDEV:
                raise
            if incoming.is_dir():
                shutil.copytree(incoming, staged, symlinks=True)
            else:
                shutil.copy2(incoming, staged)
        _set_owner_only(staged, install)
        _fsync_tree(staged)
    except OSError:
        _remove(staged)
        raise
    return staged
