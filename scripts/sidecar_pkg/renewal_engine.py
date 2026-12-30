"""Shared renewal loop for the sidecar's file-based OAuth login renewers.

Claude Code, Codex and MiniMax Code each keep a rotating refresh token in the CLI's own
credentials file, and round-tripping it has the same safety rules whoever owns the file:
renew shortly before the access token lapses, leave a file the CLI just wrote alone, never
exchange a second refresh token when saving the first answer failed, keep a rejected token
blocked until the login changes, and write the result back compare-and-swap. This module is
that state machine; each provider module keeps its own file format, request shape and
write-back.
"""

from __future__ import annotations

import logging
import os
import threading
from abc import ABC, abstractmethod
from collections.abc import Callable, Hashable
from pathlib import Path
from typing import Any

from scripts.sidecar_pkg.oauth_renewal import RefreshRejectedError


class LoginRenewer(ABC):
    """Renews the logins of one provider in the files its targets callable names.

    An instance is long-lived: the memo of rejected refresh tokens and the answers that
    could not be saved yet survive across ticks. A subclass supplies the provider's file
    format and request shape through the abstract hooks below.
    """

    #: The keep-alive provider name (app/services/refresh_policy.py::KEEP_ALIVE_PROVIDERS).
    name: str
    #: Human name of the CLI in log messages, e.g. "Claude Code".
    label: str
    #: The command that logs the CLI in again, with backticks, for the rejection warning.
    login_hint: str
    #: "inline" retries a failed save while walking the due logins; "separate" retries
    #: queued saves over every known login before renewing (a provider whose write-back
    #: can land half-way, leaving the login no longer due). A provider in "separate" mode
    #: must also set pending_makes_due = True so the keep-alive thread ticks for a queued
    #: save, and override _known_logins() when its due walk filters logins out.
    pending_mode: str = "inline"
    #: Whether a queued save alone keeps due() true so the keep-alive thread ticks.
    #: Required with pending_mode = "separate".
    pending_makes_due: bool = False

    def __init__(
        self,
        targets: Callable[[], list[Path]],
        *,
        logger: logging.Logger,
        lock: threading.Lock,
    ) -> None:
        # A callable, evaluated on every tick: login dirs change on config reload.
        if self.pending_mode == "separate" and not self.pending_makes_due:
            raise ValueError("pending_mode='separate' requires pending_makes_due=True")
        self._targets = targets
        self.logger = logger
        self._lock = lock
        self._rejected: dict[Hashable, str] = {}  # login -> refresh token the endpoint refused
        # login -> (the refresh token we spent, the response we could not save yet). The
        # exchange already happened and that token is gone, so the response is the only
        # valid login left: keep it and retry the *save* next tick instead of exchanging again.
        self._unsaved: dict[Hashable, tuple[str, dict[str, Any]]] = {}

    @abstractmethod
    def _read_logins(self, path: Path) -> list[Any]:
        """Every renewable login held in *path* (empty when there is none)."""

    @abstractmethod
    def _login_key(self, login: Any) -> Hashable:
        """Identity of a login for the memos: one file reached through two paths is one login."""

    @abstractmethod
    def _login_due(self, login: Any) -> bool:
        """True when the login's access token is near expiry or its expiry is unreadable."""

    @abstractmethod
    def _was_recently_written(self, login: Any) -> bool:
        """True when the login's file was just written by the CLI (or another renewer)."""

    @abstractmethod
    def _request_refresh(self, login: Any) -> dict[str, Any]:
        """Exchange the login's refresh token; raises RefreshRejectedError or OSError."""

    @abstractmethod
    def _write_back(self, login: Any, response: dict[str, Any]) -> str:
        """Write the renewed tokens back: "written", "superseded" or "failed"."""

    def _target_logins(self) -> list[Any]:
        """Each login in the target files; a file reachable through two paths is read once."""
        logins: list[Any] = []
        seen: set[str] = set()
        for path in self._targets():
            real = os.path.realpath(path)
            if real in seen:  # one file reachable through two paths: renew it once
                continue
            seen.add(real)
            logins.extend(self._read_logins(Path(path)))
        return logins

    def _known_logins(self) -> list[Any]:
        """Every login the sidecar currently knows -- due or not -- for queued saves.

        Override when pending_mode is "separate" and the due walk skips logins (for example
        ones in a non-renewable state) that a queued save must still be retried against.
        """
        return self._target_logins()

    def _is_due_login(self, login: Any) -> bool:
        """Not blocked by a rejection, past the lead boundary, and not just written by the CLI."""
        if self._rejected.get(self._login_key(login)) == login.refresh:
            # A re-login (new refresh token) lifts the block; the same dead one stays blocked.
            return False
        return self._login_due(login) and not self._was_recently_written(login)

    def _due_logins(self) -> list[Any]:
        return [login for login in self._target_logins() if self._is_due_login(login)]

    def _refreshed_elsewhere(self, login: Any) -> bool:
        """Whether the login now carries a different refresh token (the CLI renewed it first)."""
        key = self._login_key(login)
        return any(
            self._login_key(current) == key and current.refresh != login.refresh
            for current in self._read_logins(login.path)
        )

    def due(self) -> bool:
        return bool(self._due_logins()) or (self.pending_makes_due and bool(self._unsaved))

    def renew(self) -> bool:
        """Renew every due login; True unless one failed. Nothing due is not a failure."""
        with self._lock:
            return self._renew_locked()

    def _renew_locked(self) -> bool:
        """One tick of the renewal workflow, with the provider's lock already held."""
        if self.pending_mode == "separate":
            saved = self._finish_unsaved()
            renewed = self._renew_due_logins()
            return renewed and saved
        return self._renew_due_logins()

    def _info(self, message: str, *args: Any) -> None:
        self.logger.info(f"{self.label} keep-alive: {message}", *args)

    def _log_renewed(self, login: Any) -> None:
        self.logger.info(f"{self.label} keep-alive renewed the login in %s", login.path)

    def _warning(self, message: str, *args: Any) -> None:
        self.logger.warning(f"{self.label} keep-alive: {message}", *args)

    def _log_saved_retry(self, login: Any) -> None:
        self._info("saved the renewed login to %s (retry)", login.path)

    def _finish_unsaved(self) -> bool:
        """Complete a save that failed before; the refresh was already spent.

        Only the *save* is retried -- never a new exchange. The login may no longer be due
        (its credential was written), so this runs over every known login.
        """
        ok = True
        known = {self._login_key(login): login for login in self._known_logins()}
        for key, (spent, response) in list(self._unsaved.items()):
            login = known.get(key)
            if login is None:
                self._unsaved.pop(key, None)
                continue
            if self._pending_is_stale(login, spent, response):
                # The CLI moved on: our result is stale.
                self._unsaved.pop(key, None)
                continue
            outcome = self._write_back(login, response)
            if outcome == "failed":
                ok = False
                continue
            self._unsaved.pop(key, None)
            if outcome == "written":
                self._log_saved_retry(login)
        return ok

    def _pending_is_stale(self, login: Any, spent: str, _response: dict[str, Any]) -> bool:
        """Whether a queued answer no longer belongs to the login as it is now."""
        return login.refresh != spent

    def _renew_due_logins(self) -> bool:
        ok = True
        for login in self._due_logins():
            key = self._login_key(login)
            if self.pending_mode == "separate":
                if key in self._unsaved:
                    # A response is queued for this login: its save is retried by
                    # _finish_unsaved, and another exchange would spend a second refresh token.
                    continue
            else:
                # The retry happens inside the due loop on purpose: the failed save left the
                # file (and its mtime) untouched, so the recent-write guard never blocks our
                # own retry while a file something else just wrote is still left alone.
                pending = self._unsaved.get(key)
                if pending is not None and not self._pending_is_stale(
                    login, pending[0], pending[1]
                ):
                    outcome = self._write_back(login, pending[1])  # don't spend another token
                    if outcome == "failed":
                        ok = False
                        continue
                    self._unsaved.pop(key, None)
                    if outcome == "written":
                        self._log_saved_retry(login)
                    continue
                self._unsaved.pop(key, None)  # the file moved on: the stored response is stale
            try:
                response = self._request_refresh(login)
            except RefreshRejectedError as exc:
                # Refresh tokens are single-use, so a rejection usually means the CLI
                # refreshed first. Only an unchanged file means the login is really dead.
                if self._refreshed_elsewhere(login):
                    self._info("%s was renewed by %s first", login.path, self.label)
                    continue
                self._rejected[key] = login.refresh
                self._warning(
                    "refresh rejected for %s (%s) — log in again with %s",
                    login.path,
                    exc,
                    self.login_hint,
                )
                ok = False
                continue
            except OSError as exc:
                self._warning("refresh failed for %s: %s", login.path, exc)
                ok = False
                continue
            outcome = self._write_back(login, response)
            if outcome == "written":
                self._log_renewed(login)
            elif outcome == "superseded":
                self._info("%s changed while renewing; left as is", login.path)
            else:
                # The refresh succeeded but could not be saved, and the old token is now spent:
                # the CLI's copy is dead until we save this response. Keep it and retry.
                self._unsaved[key] = (login.refresh, response)
                self._warning(
                    "could not write the renewed login to %s; will retry saving it", login.path
                )
                ok = False
        return ok
