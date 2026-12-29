"""Persistent event timestamps and Claude CLI transcript positions."""

import hashlib
import json
import logging
import os
import tempfile
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from app.core.source_apps import CODEX, GEMINI_CLI
from scripts.sidecar_pkg.identity import canonical_account_id
from scripts.sidecar_pkg.local_paths import get_sidecar_dir, is_default_sidecar_dir
from scripts.sidecar_pkg.unread_files import FileReads, UnreadFiles

logger = logging.getLogger(__name__)

_FILE_NAME = "event-watermark.json"

# Readers that filter by this watermark and read their logs one file after another.
# A turn appended to an already-read file is older than what a later file yields,
# so their watermark stays this far behind the start of the scan. The server
# deduplicates the re-sent overlap by event id.
_SCAN_SOURCE_APPS = {"chatgpt": CODEX, "gemini": GEMINI_CLI}
_SCAN_MARGIN = timedelta(seconds=60)


def _key(provider_id: str, account_id: str) -> str:
    return f"{provider_id}|{canonical_account_id(account_id)}"


class EventWatermark:
    """Track last-successfully-pushed event timestamp per (provider_id, account_id).

    Stored in a JSON file at `path`. The sidecar uses one writer per cycle.

    With `server_url`, the file records which server its positions belong to.
    Positions of another server are dropped, so extraction starts a normal
    bootstrap window (the server deduplicates by event id).
    """

    def __init__(self, path: Path, server_url: str | None = None) -> None:
        self.path = Path(path)
        self._server_url = (server_url or "").rstrip("/") or None
        self._data: dict[str, str] = {}
        self._logins: dict[str, str] = {}
        self._transcripts: dict[str, dict[str, Any]] = {}
        self._pending_transcripts: dict[str, dict[str, Any]] = {}
        self._unread = UnreadFiles()
        self._dirty = False
        self._server_changed = False
        self._caps: dict[str, datetime] = {}
        # Replaces a time in the future. Taken before any log is read, so a
        # turn written during this cycle is still later than it.
        self._opened = datetime.now(UTC)
        self._load()

    def _load(self) -> None:
        stored_url = None
        loaded = False
        try:
            text = self.path.read_text()
            data = json.loads(text)
            raw = data.get("last_pushed_ts", {})
            stored_url = data.get("server_url")
            loaded = True
            transcripts = data.get("anthropic_transcripts")
            if isinstance(transcripts, dict):
                self._transcripts = transcripts
            logins = data.get("logins")
            if isinstance(logins, dict):
                self._logins = {k: v for k, v in logins.items() if isinstance(v, str)}
            self._unread = UnreadFiles(data.get("unread_files"))
        except (FileNotFoundError, json.JSONDecodeError, AttributeError):
            raw = {}
        # Fold keys written before account ids were canonicalized (e.g.
        # ``anthropic|Alice@X.com``) onto the canonical key, keeping the
        # latest timestamp — otherwise the first cycle after an upgrade
        # would re-extract the whole bootstrap window.
        self._data = {}
        for key, ts in raw.items() if isinstance(raw, dict) else ():
            provider_id, sep, account_id = key.partition("|")
            ckey = _key(provider_id, account_id) if sep else key
            if ckey not in self._data or _parse(ts) > _parse(self._data[ckey]):
                self._data[ckey] = ts
        self._bind_server(stored_url, loaded)
        self._clamp_future()

    def _clamp_future(self) -> None:
        """Replace stored times in the future (the host clock ran ahead) with now."""
        future = [key for key, ts in self._data.items() if _parse(ts) > self._opened]
        if not future:
            return
        for key in future:
            self._data[key] = self._opened.isoformat()
        # Saved at once: clamping again on every load would move the watermark
        # to each new cycle's start and skip the turns in between.
        try:
            self._save()
        except OSError as e:
            self._dirty = True
            logger.warning(f"Could not reset a future time in the event watermark: {e}")

    def _bind_server(self, stored_url: object, loaded: bool) -> None:
        if self._server_url is None:
            self._server_url = stored_url if isinstance(stored_url, str) else None
        elif stored_url and stored_url != self._server_url:
            logger.info("Server URL changed: reading the bootstrap window of events again")
            self._data = {}
            self._transcripts = {}
            self._unread = UnreadFiles()
            # Saved by the next commit, i.e. once the new server accepted a push.
            self._server_changed = True
            self._dirty = True
        elif loaded and not stored_url:
            # A file from before the URL was recorded: adopt it now, so a later
            # server change is noticed even if nothing is pushed first.
            try:
                self._save()
            except OSError as e:
                logger.warning(f"Could not record the server URL in the event watermark: {e}")

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        file = tempfile.NamedTemporaryFile(
            "w", dir=self.path.parent, prefix=".event-watermark-", delete=False
        )
        tmp = Path(file.name)
        try:
            with file:
                state: dict[str, Any] = {
                    "last_pushed_ts": self._data,
                    "anthropic_transcripts": self._transcripts,
                    "logins": self._logins,
                }
                if self._unread.data:
                    state["unread_files"] = self._unread.data
                if self._server_url:
                    state["server_url"] = self._server_url
                json.dump(state, file)
            os.replace(tmp, self.path)
        finally:
            tmp.unlink(missing_ok=True)

    def anthropic_transcript(self, path: Path, account_id: str) -> dict[str, Any]:
        cursor = self._transcripts.get(str(path), {})
        return cursor if isinstance(cursor, dict) and cursor.get("account") == account_id else {}

    def stage_anthropic_transcripts(self, cursors: dict[str, dict[str, Any]]) -> None:
        self._pending_transcripts.update(cursors)

    def commit(self) -> None:
        """Save the accepted cycle's timestamps and scan positions together."""
        if self._pending_transcripts:
            self._transcripts.update(self._pending_transcripts)
            self._dirty = True
        if self._unread.pending:
            self._unread.commit()
            self._dirty = True
        if self._dirty:
            self._save()
            self._dirty = False
            self._server_changed = False
            self._pending_transcripts.clear()

    def last_pushed(self, provider_id: str, account_id: str) -> datetime | None:
        """Return the last pushed ts for (provider_id, account_id), or None."""
        v = self._data.get(_key(provider_id, account_id))
        if not v:
            return None
        try:
            return datetime.fromisoformat(v.replace("Z", "+00:00"))
        except ValueError:
            return None

    def note_login(self, slot: str, provider_id: str, account_id: str) -> None:
        """Record the account a CLI login (``slot``) is signed in to right now.

        When it changes from one account to another, the new account's watermark
        moves up to the previous one's: what is older was made under that login.
        What is newer was never pushed, so it goes to the new account instead
        of being lost. Without a previous watermark nothing was pushed, so the
        old account's unread files go to the new one too. ``default`` is not a
        login and leaves the record alone.
        """
        account = canonical_account_id(account_id)
        previous = self._logins.get(slot)
        if account == "default" or previous == account:
            return
        self._logins[slot] = account
        if previous:
            old_key = _key(provider_id, previous)
            directory = slot.partition("|path:")[2] or None
            if boundary := self.last_pushed(provider_id, previous):
                self.advance(provider_id, account, boundary, persist=False)
                self._unread.close(old_key, boundary, directory)
            else:
                self._unread.hand_over(old_key, _key(provider_id, account), directory)
        # Saved at once: a failed push must not make the next cycle forget the switch.
        # Not while a server change waits for its first push: saving would drop the
        # old server's positions, and the next cycle detects the switch again.
        if not self._server_changed:
            self._save()

    def prune_unread(self, provider_id: str, bootstrap_days: int) -> datetime:
        """Drop deleted and expired unread files; returns the bootstrap window's start.

        Saved by the next :meth:`commit`.
        """
        window_start = datetime.now(UTC) - timedelta(days=bootstrap_days)
        if self._unread.prune(provider_id, window_start):
            self._dirty = True
        return window_start

    def begin_read(
        self,
        provider_id: str,
        account_id: str,
        paths: Iterable[Path],
        since: datetime,
        bootstrap_days: int,
    ) -> FileReads:
        """The files of one parser run; hand the result to :meth:`finish_read`."""
        window_start = self.prune_unread(provider_id, bootstrap_days)
        return self._unread.begin(_key(provider_id, account_id), paths, max(since, window_start))

    def finish_read(self, reads: FileReads) -> None:
        """Remember what could not be read, before the watermark can move past it.

        Files read this time are forgotten by :meth:`commit`.
        """
        # Not while a server change waits for its first push (see note_login).
        if self._unread.finish(reads) and not self._server_changed:
            self._save()
            self._dirty = False

    def start_scan(self, provider_id: str) -> None:
        """Call before reading a provider's logs; limits how far :meth:`advance` can go.

        Does nothing for providers whose reader is not listed in ``_SCAN_SOURCE_APPS``.
        """
        if provider_id in _SCAN_SOURCE_APPS:
            self._caps.setdefault(provider_id, datetime.now(UTC) - _SCAN_MARGIN)

    def advance(
        self, provider_id: str, account_id: str, ts: datetime, *, persist: bool = True
    ) -> None:
        """Move the watermark forward to ts (no-op if ts is not later than current).

        A ts in the future is stored as the time this watermark was opened. Its
        event is sent again each cycle until the clock passes it, and the server
        deduplicates it. For a far-future ts (a bogus year after an RTC reset) that
        means every cycle until the log rotates or the entry is fixed.
        After :meth:`start_scan`, ts is limited to that scan's cap.
        """
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=UTC)
        now = datetime.now(UTC)
        if ts > now:
            # The clock may have stepped back since this watermark was opened.
            ts = min(self._opened, now)
        cap = self._caps.get(provider_id)
        if cap is not None:
            ts = min(ts, cap)
        key = _key(provider_id, account_id)
        cur = self.last_pushed(provider_id, account_id)
        if cur is None or ts > cur:
            self._data[key] = ts.isoformat()
            self._dirty = True
        if persist and self._dirty:
            self._save()
            self._dirty = False


def open_event_watermark(server_url: str | None) -> EventWatermark:
    """The watermark of this sidecar's config directory, tied to ``server_url``."""
    path = get_sidecar_dir() / _FILE_NAME
    _migrate_legacy_file(path)
    return EventWatermark(path, server_url)


def _migrate_legacy_file(path: Path) -> None:
    """Move the file of older versions into the default config directory, once.

    A custom ``RUNWAY_CONFIG_DIR`` (a dev run) must not take the installed
    sidecar's positions. A failure raises ``OSError``: the cycle then sends no
    events and retries, instead of starting over.
    """
    legacy = Path.home() / ".config" / "runway-sidecar" / _FILE_NAME
    if path.exists() or not legacy.is_file() or not is_default_sidecar_dir(path.parent):
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{_FILE_NAME}.migrating")
    try:
        tmp.write_bytes(legacy.read_bytes())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    try:
        legacy.unlink()
    except OSError as e:
        logger.debug(f"Could not remove the old event watermark {legacy}: {e}")


def is_foreign_event(provider_id: str, source_app: str | None) -> bool:
    """True for another client's usage billed to a scanned provider (Hermes on Gemini).

    Such an event must not move that provider's watermark: its own reader may
    not have run this cycle.
    """
    native = _SCAN_SOURCE_APPS.get(provider_id)
    return native is not None and source_app not in (None, native)


def _parse(ts: str) -> datetime:
    """Parse a stored watermark ts for comparison; unparseable sorts oldest."""
    try:
        dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except ValueError:
        return datetime.min.replace(tzinfo=UTC)
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


_HEAD_BYTES = 4 * 1024
_TAIL_BYTES = 64 * 1024


def transcript_fingerprint(path: Path, end: int) -> str:
    """Digest a committed region: all of it while it fits the window, else head and tail.

    The committed region is re-checked on every scan, so hashing it whole
    would re-read the whole transcript history each cycle and leave the
    per-cycle byte budget. A region up to the window size is hashed in full;
    a larger one contributes only its head and its tail, which is where a
    rewrite lands: Claude Code rewrites a transcript in place, and the bytes
    that change sit at the end of the file. The middle of a larger region is
    not covered here. Both transcript readers close that gap with per-chunk
    digests and a rolling audit (``transcript_audit``).
    """
    head = min(end, _HEAD_BYTES)
    tail_start = max(head, end - _TAIL_BYTES)
    digest = hashlib.sha256()
    digest.update(head.to_bytes(8, "big"))
    digest.update((end - tail_start).to_bytes(8, "big"))
    with path.open("rb") as f:
        block = f.read(head)
        if block:
            digest.update(block)
        if end > head:
            f.seek(tail_start)
            remaining = end - tail_start
            while remaining > 0:
                chunk = f.read(min(remaining, 1024 * 1024))
                if not chunk:
                    break
                digest.update(chunk)
                remaining -= len(chunk)
    return digest.hexdigest()
