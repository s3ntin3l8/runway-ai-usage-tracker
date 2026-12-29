"""Keep a renewed login on disk until it is safely in the CLI's own file.

A refresh token is spent the moment the endpoint answers, so the answer is written here (the
sidecar's config directory, readable by the owner only) before the CLI's file is touched. A
sidecar that stops in between finishes the write on its next start instead of losing the login.
The old tokens are kept only as hashes, to tell whether the CLI's file has moved on.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import os
import tempfile
from pathlib import Path
from typing import Any

from scripts.sidecar_pkg import win_acl
from scripts.sidecar_pkg.local_paths import get_sidecar_dir

logger = logging.getLogger(__name__)


def digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8", "surrogatepass")).hexdigest()


def login_key(path: Path) -> str:
    """One file reached through two paths (a symlinked data dir) is one login."""
    return os.path.realpath(path)


class RecoveryStore:
    """One pending record per login file, on disk and (in case the disk fails) in memory."""

    def __init__(self, prefix: str) -> None:
        self._prefix = prefix
        self._memory: dict[str, dict[str, Any]] = {}

    def _dir(self) -> Path:
        return get_sidecar_dir() / "recovery"

    def _file(self, key: str) -> Path:
        return self._dir() / f"{self._prefix}-{digest(key)[:32]}.json"

    def records(self) -> list[dict[str, Any]]:
        found: dict[str, dict[str, Any]] = {}
        for file in sorted(self._dir().glob(f"{self._prefix}-*.json")):
            record = self._load(file)
            if record is not None:
                found[login_key(Path(record["path"]))] = record
        found.update(self._memory)
        return list(found.values())

    def get(self, key: str) -> dict[str, Any] | None:
        return self._memory.get(key) or self._load(self._file(key))

    def _load(self, file: Path) -> dict[str, Any] | None:
        try:
            record = json.loads(file.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except (OSError, ValueError):
            logger.warning("keep-alive: cannot read the recovery file %s", file)
            return None
        if not isinstance(record, dict) or not isinstance(record.get("response"), dict):
            return None
        return record if isinstance(record.get("path"), str) else None

    def save(self, key: str, record: dict[str, Any]) -> bool:
        """Remember *record*; False if it could only be kept in memory."""
        self._memory[key] = record
        tmp = None
        try:
            directory = self._dir()
            directory.mkdir(mode=0o700, parents=True, exist_ok=True)
            # mkstemp creates the file 0600; Windows needs its access list set as well,
            # before any token is in it.
            fd, tmp = tempfile.mkstemp(dir=directory, prefix=".recovery-", suffix=".tmp")
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                if not win_acl.restrict_to_owner(Path(tmp)):
                    raise OSError("could not restrict the recovery file")
                json.dump(record, f)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self._file(key))
        except OSError:
            if tmp is not None:
                with contextlib.suppress(OSError):
                    os.unlink(tmp)
            return False
        return True

    def discard(self, key: str) -> None:
        self._memory.pop(key, None)
        try:
            self._file(key).unlink(missing_ok=True)
        except OSError:
            # It no longer matches the CLI's file, so the next round discards it again.
            logger.warning("keep-alive: could not remove the recovery file %s", self._file(key))
