"""Log files the Codex and Gemini readers could not read, and what is still owed from them.

The timestamp watermark moves on with the files that could be read, so each
unreadable file keeps its own position (#1912). An entry holds ``[since, until]``
ranges; ``until`` is ``None`` until the CLI login changes, after which later
turns of that file belong to the other account. An account that never pushed
anything hands its open ranges to the new one instead.
"""

import logging
import os
from collections.abc import Iterable
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

# A position is dropped this long after it left the bootstrap window. Without the
# margin, a file that failed with no newer watermark (first run, long idle
# account) sits on the window's edge and would be dropped on the next cycle.
_EXPIRY_MARGIN = timedelta(days=7)


def _parse(value: Any) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed.tzinfo else None


def _is_gone(path: Path | str) -> bool:
    """True only when the file is missing from a directory that is there.

    A missing directory can be a network home that is briefly away.
    """
    try:
        os.stat(path)
    except FileNotFoundError:
        return os.path.isdir(os.path.dirname(path))
    except OSError:
        return False
    return False


class FileReads:
    """One parser run: which remembered ranges to read, and which files failed.

    The default instance remembers nothing (the backfill scripts).
    """

    def __init__(
        self,
        key: str = "",
        ranges: dict[Path, list[tuple[datetime, datetime | None]]] | None = None,
        position: datetime | None = None,
    ) -> None:
        self.key = key
        self.ranges = ranges or {}
        # Where a file that fails now still has to be read from.
        self.position = position
        self.paths: list[Path] = []
        self.unreadable: set[Path] = set()

    def covers(self, path: Path, ts: datetime) -> bool:
        """True when ``ts`` is still owed from ``path`` though the watermark passed it."""
        return any(
            since < ts and (until is None or ts <= until)
            for since, until in self.ranges.get(path, ())
        )

    def failed(self, path: Path, error: Exception, logger: logging.Logger) -> None:
        if isinstance(error, FileNotFoundError) and _is_gone(path):
            return  # deleted between listing and opening
        # A remembered file was already reported.
        if path not in self.ranges and path not in self.unreadable:
            logger.warning("Could not read log file %s (%s)", path.name, type(error).__name__)
        self.unreadable.add(path)


class UnreadFiles:
    """The ``unread_files`` part of ``event-watermark.json``.

    ``data`` maps a watermark key to ``{real path: [[since, until], ...]}``.
    """

    def __init__(self, raw: Any = None) -> None:
        self.data: dict[str, dict[str, list[list[str | None]]]] = {}
        self._read: set[tuple[str, str]] = set()
        for key, files in raw.items() if isinstance(raw, dict) else ():
            for path, ranges in files.items() if isinstance(files, dict) else ():
                valid = [
                    r
                    for r in (ranges if isinstance(ranges, list) else ())
                    if isinstance(r, list) and len(r) == 2 and _parse(r[0])
                ]
                if valid:
                    self.data.setdefault(key, {})[path] = valid

    def prune(self, provider_id: str, window_start: datetime) -> bool:
        """Drop deleted files and expired ranges, for every account of the provider."""
        changed = False
        limit = window_start - _EXPIRY_MARGIN
        for key in [k for k in self.data if k.startswith(f"{provider_id}|")]:
            files = self.data[key]
            for path in list(files):
                kept = [r for r in files[path] if (_parse(r[0]) or limit) > limit]
                if not kept or _is_gone(path):
                    del files[path]
                    changed = True
                elif kept != files[path]:
                    files[path] = kept
                    changed = True
            if not files:
                del self.data[key]
        return changed

    def begin(self, key: str, paths: Iterable[Path], position: datetime) -> FileReads:
        files = self.data.get(key, {})
        ranges: dict[Path, list[tuple[datetime, datetime | None]]] = {}
        paths = list(paths)
        for path in paths if files else ():
            stored = files.get(os.path.realpath(path))
            if stored:
                ranges[path] = [
                    (since, _parse(until)) for start, until in stored if (since := _parse(start))
                ]
        reads = FileReads(key, ranges, position)
        reads.paths = paths
        return reads

    def finish(self, reads: FileReads) -> bool:
        """Remember the files that failed; stage the ones read for :meth:`commit`.

        Returns True when the stored state changed.
        """
        changed = False
        for path in reads.paths:
            real = os.path.realpath(path) if path in reads.ranges else None
            if path in reads.unreadable:
                ranges = self.data.setdefault(reads.key, {}).setdefault(os.path.realpath(path), [])
                if reads.position and not any(until is None for _, until in ranges):
                    ranges.append([reads.position.isoformat(), None])
                    changed = True
            elif real:
                self._read.add((reads.key, real))
        return changed

    def close(self, key: str, until: datetime, directory: str | None) -> bool:
        """The login behind ``key`` changed: its files owe nothing newer than ``until``."""
        changed = False
        for path, ranges in self.data.get(key, {}).items():
            if directory and not Path(path).is_relative_to(directory):
                continue
            for entry in ranges:
                if entry[1] is None:
                    entry[1] = until.isoformat()
                    changed = True
        return changed

    def hand_over(self, old_key: str, new_key: str, directory: str | None) -> None:
        """Move the open ranges behind ``old_key`` to the account that replaced it."""
        files = self.data.get(old_key, {})
        for path in list(files):
            if directory and not Path(path).is_relative_to(directory):
                continue
            moved = [entry for entry in files[path] if entry[1] is None]
            if not moved:
                continue
            files[path] = [entry for entry in files[path] if entry[1] is not None]
            if not files[path]:
                del files[path]
            self.data.setdefault(new_key, {}).setdefault(path, []).extend(moved)
        if not files:
            self.data.pop(old_key, None)

    @property
    def pending(self) -> bool:
        return bool(self._read)

    def commit(self) -> None:
        """The server accepted the push with these files' turns."""
        for key, path in self._read:
            files = self.data.get(key, {})
            files.pop(path, None)
            if not files:
                self.data.pop(key, None)
        self._read.clear()
