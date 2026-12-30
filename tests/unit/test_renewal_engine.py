"""LoginRenewer: the shared renewal state machine."""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from scripts.sidecar_pkg.renewal_engine import LoginRenewer


@dataclass
class _Login:
    path: Path
    refresh: str


def _response() -> dict[str, Any]:
    return {"access_token": "a-new", "refresh_token": "r-new"}


class _Renewer(LoginRenewer):
    name = "fake"
    label = "Fake CLI"
    login_hint = "`fake login`"

    def __init__(
        self,
        logins: list[_Login],
        *,
        write_outcome: str = "failed",
        due: bool = True,
    ) -> None:
        super().__init__(
            lambda: [login.path for login in logins],
            logger=logging.getLogger("test_renewal_engine"),
            lock=threading.Lock(),
        )
        self.logins = logins
        self.write_outcome = write_outcome
        self.due_flag = due
        self.exchanges: list[str] = []
        self.writes: list[tuple[str, str]] = []

    def _read_logins(self, path: Path) -> list[_Login]:
        return [login for login in self.logins if login.path == path]

    def _login_key(self, login: _Login) -> str:
        return str(login.path)

    def _login_due(self, login: _Login) -> bool:
        return self.due_flag

    def _was_recently_written(self, login: _Login) -> bool:
        return False

    def _request_refresh(self, login: _Login) -> dict[str, Any]:
        self.exchanges.append(login.refresh)
        return _response()

    def _write_back(self, login: _Login, response: dict[str, Any]) -> str:
        self.writes.append((login.refresh, str(response["access_token"])))
        return self.write_outcome


class _SeparateRenewer(_Renewer):
    pending_mode = "separate"
    pending_makes_due = True


class _UnpairedSeparateRenewer(_Renewer):
    pending_mode = "separate"


def test_separate_mode_requires_pending_makes_due():
    with pytest.raises(ValueError, match="pending_makes_due"):
        _UnpairedSeparateRenewer([])


def test_separate_mode_retries_a_failed_queued_save_without_a_second_exchange():
    login = _Login(Path("login.json"), "r-old")
    renewer = _SeparateRenewer([login], write_outcome="failed")
    key = renewer._login_key(login)
    renewer._unsaved[key] = ("r-old", _response())

    assert renewer.due() is True
    assert renewer.renew() is False
    assert renewer.exchanges == []
    assert renewer.writes == [("r-old", "a-new")]
    assert key in renewer._unsaved


def test_separate_mode_drops_a_queued_save_whose_login_vanished():
    login = _Login(Path("gone.json"), "r-old")
    renewer = _SeparateRenewer([], write_outcome="written")
    renewer._unsaved[renewer._login_key(login)] = ("r-old", _response())

    assert renewer.renew() is True
    assert renewer.writes == []
    assert renewer._unsaved == {}


def test_separate_mode_drops_a_stale_queued_save():
    login = _Login(Path("login.json"), "r-newer")
    renewer = _SeparateRenewer([login], write_outcome="written", due=False)
    renewer._unsaved[renewer._login_key(login)] = ("r-old", _response())

    assert renewer.renew() is True
    assert renewer.writes == []
    assert renewer._unsaved == {}


def test_inline_mode_keeps_a_queued_save_that_fails_again_without_re_exchanging():
    login = _Login(Path("login.json"), "r-old")
    renewer = _Renewer([login], write_outcome="failed")
    key = renewer._login_key(login)
    renewer._unsaved[key] = ("r-old", _response())

    assert renewer.renew() is False
    assert renewer.exchanges == []
    assert renewer.writes == [("r-old", "a-new")]
    assert key in renewer._unsaved
