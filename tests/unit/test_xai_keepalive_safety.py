"""The xAI keep-alive next to a running Grok CLI: its lock, the recovery file, ``expires_at``
and the file's permissions."""

import base64
import json
import logging
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from scripts.sidecar_pkg import grok_lock, renewal_recovery, win_acl, xai_renewer
from scripts.sidecar_pkg.local_paths import get_sidecar_dir
from scripts.sidecar_pkg.xai_renewer import XaiRenewer

# The lock and the access list are per-OS code, so the native Windows gate runs these too.
pytestmark = pytest.mark.windows

ROOT = Path(__file__).resolve().parents[2]
SCOPE = "https://auth.x.ai::client"
NEW_REFRESH = "SECRET-NEW-REFRESH"
CURSOR = {"key": "cursor-key", "refresh_token": "cursor-refresh", "note": "ünïcode", "n": 1.5}

# Holds Grok's lock from a second process until stdin closes; with a second file argument it
# first copies that over the auth file, as a CLI renewing under the lock would.
_HOLDER = """
import shutil, sys, time
from pathlib import Path
from scripts.sidecar_pkg.grok_lock import grok_auth_lock
auth = Path(sys.argv[1])
with grok_auth_lock(auth) as lock:
    assert lock is not None
    print("ready", flush=True)
    if len(sys.argv) > 2:
        time.sleep(1)
        shutil.copyfile(sys.argv[2], auth)
    else:
        sys.stdin.read()
"""


@pytest.fixture(autouse=True)
def _own_config_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("RUNWAY_CONFIG_DIR", str(tmp_path / "runway"))


def _jwt(exp: float) -> str:
    def b64(obj: dict) -> str:
        return base64.urlsafe_b64encode(json.dumps(obj).encode()).decode().rstrip("=")

    return f"{b64({'alg': 'none'})}.{b64({'exp': int(exp)})}.sig"


def _grok(path: Path, *, exp: float | None = None, refresh: str = "g-old", **extra) -> Path:
    entry = {
        "key": _jwt(time.time() - 10 if exp is None else exp),
        "refresh_token": refresh,
        "expires_at": "2020-01-01T00:00:00Z",
        **extra,
    }
    path.write_text(json.dumps({"cursor::session": CURSOR, SCOPE: entry}), encoding="utf-8")
    path.chmod(0o600)
    return path


def _entry(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))[SCOPE]


def _endpoint(monkeypatch, **response):
    calls: list[str] = []
    response = {
        "access_token": _jwt(time.time() + 3600),
        "refresh_token": NEW_REFRESH,
        **response,
    }

    def fake(refresh_token):
        calls.append(refresh_token)
        return response

    monkeypatch.setattr(xai_renewer, "request_refresh", fake)
    return calls, response


def _records() -> list[Path]:
    return sorted((get_sidecar_dir() / "recovery").glob("*"))


def _fail_replacing(monkeypatch, target: Path) -> None:
    real = os.replace

    def replace(src, dst):
        if os.path.realpath(dst) == os.path.realpath(target):
            raise OSError("in use")
        real(src, dst)

    monkeypatch.setattr(os, "replace", replace)


def _holder(auth: Path, *extra: str) -> subprocess.Popen:
    process = subprocess.Popen(  # noqa: S603
        [sys.executable, "-c", _HOLDER, str(auth), *extra],
        cwd=ROOT,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    assert process.stdout.readline().strip() == "ready"
    return process


class TestLock:
    def test_busy_lock_means_no_token_request_and_no_change(self, tmp_path, monkeypatch):
        monkeypatch.setattr(grok_lock, "LOCK_WAIT_SECONDS", 0.3)
        auth = _grok(tmp_path / "auth.json")
        before = auth.read_bytes()
        calls, _ = _endpoint(monkeypatch)
        other = _holder(auth)
        try:
            assert XaiRenewer([(auth, "grok")]).renew() is True  # skipped, not failed
        finally:
            other.communicate()
        assert calls == []
        assert auth.read_bytes() == before
        assert (tmp_path / "auth.json.lock").exists()

    def test_busy_lock_does_not_hold_up_another_login(self, tmp_path, monkeypatch):
        monkeypatch.setattr(grok_lock, "LOCK_WAIT_SECONDS", 0.3)
        auth = _grok(tmp_path / "auth.json")
        opencode = tmp_path / "opencode.json"
        login = {"access": _jwt(1), "refresh": "oc-old"}
        opencode.write_text(json.dumps({"xai": login}))
        calls, _ = _endpoint(monkeypatch)
        other = _holder(auth)
        try:
            XaiRenewer([(auth, "grok"), (opencode, "opencode")]).renew()
        finally:
            other.communicate()
        assert calls == ["oc-old"]

    def test_login_changed_while_waiting_is_left_alone(self, tmp_path, monkeypatch):
        auth = _grok(tmp_path / "auth.json")
        theirs = _grok(tmp_path / "theirs.json", exp=time.time() + 7200, refresh="g-cli")
        calls, _ = _endpoint(monkeypatch)
        other = _holder(auth, str(theirs))
        try:
            assert XaiRenewer([(auth, "grok")]).renew() is True
        finally:
            other.communicate()
        assert calls == []
        assert auth.read_bytes() == theirs.read_bytes()

    def test_lock_is_held_across_the_request_and_released_after(self, tmp_path, monkeypatch):
        monkeypatch.setattr(grok_lock, "LOCK_WAIT_SECONDS", 0)
        auth = _grok(tmp_path / "auth.json")
        during: list[bool] = []

        def fake(refresh_token):
            with grok_lock.grok_auth_lock(auth) as lock:
                during.append(lock is not None)
            return {"access_token": _jwt(time.time() + 3600)}

        monkeypatch.setattr(xai_renewer, "request_refresh", fake)
        assert XaiRenewer([(auth, "grok")]).renew() is True
        assert during == [False]
        with grok_lock.grok_auth_lock(auth) as lock:
            assert lock is not None

    def test_lock_is_held_while_the_login_is_written(self, tmp_path, monkeypatch):
        monkeypatch.setattr(grok_lock, "LOCK_WAIT_SECONDS", 0)
        auth = _grok(tmp_path / "auth.json")
        during: list[bool] = []
        real = xai_renewer.write_back

        def probe(login, response):
            with grok_lock.grok_auth_lock(auth) as lock:
                during.append(lock is not None)
            return real(login, response)

        monkeypatch.setattr(xai_renewer, "write_back", probe)
        _endpoint(monkeypatch)
        assert XaiRenewer([(auth, "grok")]).renew() is True
        assert during == [False]
        with grok_lock.grok_auth_lock(auth) as lock:
            assert lock is not None

    def test_holder_is_recorded_as_pid_and_epoch(self, tmp_path):
        auth = tmp_path / "auth.json"
        lock_file = tmp_path / "auth.json.lock"
        lock_file.write_text("999999999999:1")
        with grok_lock.grok_auth_lock(auth) as lock:
            assert lock is not None and lock.held()
        pid, epoch = lock_file.read_text().split(":")
        assert int(pid) == os.getpid()
        assert abs(int(epoch) - time.time()) < 10

    def test_lock_file_is_closed_when_locking_raises(self, tmp_path, monkeypatch):
        opened: list[int] = []

        def boom(fd):
            opened.append(fd)
            raise RuntimeError("no lock call")

        monkeypatch.setattr(grok_lock, "_try_lock", boom)
        with pytest.raises(RuntimeError), grok_lock.grok_auth_lock(tmp_path / "auth.json"):
            pass
        with pytest.raises(OSError):
            os.fstat(opened[0])

    def test_unopenable_lock_is_skipped(self, tmp_path, monkeypatch):
        monkeypatch.setattr(grok_lock, "LOCK_WAIT_SECONDS", 0)
        with grok_lock.grok_auth_lock(tmp_path / "missing" / "auth.json") as lock:
            assert lock is None

    @pytest.mark.skipif(sys.platform == "win32", reason="an open file cannot be removed there")
    def test_replaced_lock_file_leaves_the_login_to_the_recovery_file(self, tmp_path, monkeypatch):
        auth = _grok(tmp_path / "auth.json")
        before = auth.read_bytes()

        def fake(refresh_token):
            (tmp_path / "auth.json.lock").unlink()
            return {"access_token": _jwt(time.time() + 3600), "refresh_token": NEW_REFRESH}

        monkeypatch.setattr(xai_renewer, "request_refresh", fake)
        assert XaiRenewer([(auth, "grok")]).renew() is False
        assert auth.read_bytes() == before
        assert XaiRenewer([(auth, "grok")]).renew() is True
        assert _entry(auth)["refresh_token"] == NEW_REFRESH


class TestRecovery:
    def test_failed_replace_is_finished_by_a_new_renewer(self, tmp_path, monkeypatch, caplog):
        auth = _grok(tmp_path / "auth.json")
        old_access = _entry(auth)["key"]
        calls, response = _endpoint(monkeypatch)
        with caplog.at_level(logging.DEBUG):
            with monkeypatch.context() as m:
                _fail_replacing(m, auth)
                assert XaiRenewer([(auth, "grok")]).renew() is False
            [record] = _records()
            saved = record.read_text(encoding="utf-8")
            assert NEW_REFRESH in saved
            assert "g-old" not in saved and old_access not in saved
            if sys.platform != "win32":
                assert record.stat().st_mode & 0o777 == 0o600
                assert record.parent.stat().st_mode & 0o777 == 0o700
            else:
                assert win_acl.dacl_sddl(record).count("(") == 1

            restarted = XaiRenewer([(auth, "grok")])
            assert restarted.due() is True
            assert restarted.renew() is True

        assert calls == ["g-old"]
        assert _entry(auth)["refresh_token"] == NEW_REFRESH
        assert _entry(auth)["key"] == response["access_token"]
        assert _records() == []
        for token in (NEW_REFRESH, response["access_token"], old_access, "g-old"):
            assert token not in caplog.text

    def test_no_new_request_while_the_save_still_fails(self, tmp_path, monkeypatch):
        auth = _grok(tmp_path / "auth.json")
        calls, _ = _endpoint(monkeypatch)
        _fail_replacing(monkeypatch, auth)
        for _ in range(3):
            assert XaiRenewer([(auth, "grok")]).renew() is False
        assert calls == ["g-old"]

    def test_pending_save_waits_for_the_lock(self, tmp_path, monkeypatch):
        monkeypatch.setattr(grok_lock, "LOCK_WAIT_SECONDS", 0.3)
        auth = _grok(tmp_path / "auth.json")
        calls, _ = _endpoint(monkeypatch)
        with monkeypatch.context() as m:
            _fail_replacing(m, auth)
            XaiRenewer([(auth, "grok")]).renew()
        before = auth.read_bytes()
        other = _holder(auth)
        try:
            assert XaiRenewer([(auth, "grok")]).renew() is True
        finally:
            other.communicate()
        assert auth.read_bytes() == before
        assert calls == ["g-old"] and len(_records()) == 1

    @pytest.mark.parametrize("change", ["replaced", "logged out", "file removed"])
    def test_record_for_a_login_the_cli_moved_on_from_is_discarded(
        self, tmp_path, monkeypatch, change
    ):
        auth = _grok(tmp_path / "auth.json")
        calls, _ = _endpoint(monkeypatch)
        with monkeypatch.context() as m:
            _fail_replacing(m, auth)
            XaiRenewer([(auth, "grok")]).renew()

        if change == "replaced":
            _grok(auth, exp=time.time() + 7200, refresh="g-cli")
        elif change == "logged out":
            auth.write_text(json.dumps({"cursor::session": CURSOR}))
        else:
            auth.unlink()
        before = auth.read_bytes() if auth.exists() else None

        assert XaiRenewer([(auth, "grok")]).due() is False
        assert _records() == []
        assert (auth.read_bytes() if auth.exists() else None) == before
        assert calls == ["g-old"]

    def test_unreadable_file_keeps_the_record(self, tmp_path, monkeypatch):
        auth = _grok(tmp_path / "auth.json")
        calls, _ = _endpoint(monkeypatch)
        with monkeypatch.context() as m:
            _fail_replacing(m, auth)
            XaiRenewer([(auth, "grok")]).renew()
        auth.write_text("{half")
        assert XaiRenewer([(auth, "grok")]).renew() is False
        assert len(_records()) == 1 and calls == ["g-old"]

    def test_disk_trouble_falls_back_to_memory(self, tmp_path, monkeypatch, caplog):
        auth = _grok(tmp_path / "auth.json")
        calls, _ = _endpoint(monkeypatch)
        renewer = XaiRenewer([(auth, "grok")])
        with monkeypatch.context() as m:
            m.setattr(renewal_recovery.win_acl, "restrict_to_owner", lambda path: False)
            _fail_replacing(m, auth)
            assert renewer.renew() is False
        assert _records() == []
        assert "in memory only" in caplog.text
        assert renewer.renew() is True
        assert calls == ["g-old"] and _entry(auth)["refresh_token"] == NEW_REFRESH

    def test_damaged_record_is_ignored(self, tmp_path):
        directory = get_sidecar_dir() / "recovery"
        directory.mkdir(parents=True)
        (directory / "xai-broken.json").write_text("{half")
        (directory / "xai-odd.json").write_text("[]")
        assert XaiRenewer([(tmp_path / "none.json", "grok")]).due() is False


class TestExpiresAt:
    @pytest.mark.parametrize(
        ("before", "after"),
        [
            ("2020-01-01T00:00:00Z", "2033-05-18T03:33:20Z"),
            ("2020-01-01T00:00:00.123456Z", "2033-05-18T03:33:20.000000Z"),
            ("2020-01-01T00:00:00.123456789Z", "2033-05-18T03:33:20.000000000Z"),
            ("2020-01-01T02:00:00.5+02:00", "2033-05-18T03:33:20.0+00:00"),
            ("2020-01-01 00:00:00", "2033-05-18 03:33:20"),
            ("2020-01-01t00:00:00z", "2033-05-18t03:33:20z"),
            ("never", "never"),
            ("", ""),
            ("1577836800.0", "1577836800.0"),
            (1_577_836_800, 2_000_000_000),
            (1_577_836_800_000, 2_000_000_000_000),
            ("1577836800", "2000000000"),
            (None, None),
        ],
    )
    def test_keeps_the_entrys_format(self, tmp_path, monkeypatch, before, after):
        auth = _grok(tmp_path / "auth.json", expires_at=before)
        _endpoint(monkeypatch, access_token=_jwt(2_000_000_000))
        XaiRenewer([(auth, "grok")]).renew()
        assert _entry(auth)["expires_at"] == after

    def test_uses_expires_in_for_an_opaque_token_even_after_a_restart(self, tmp_path, monkeypatch):
        auth = _grok(tmp_path / "auth.json")
        _endpoint(monkeypatch, access_token="opaque", expires_in=3600)
        with monkeypatch.context() as m:
            _fail_replacing(m, auth)
            XaiRenewer([(auth, "grok")]).renew()
        exchanged = time.time()
        monkeypatch.setattr(time, "time", lambda: exchanged + 900)  # saved later, same expiry
        # An opaque Grok token has no readable expiry, so it is due again at once: look only
        # at the pending save.
        monkeypatch.setattr(xai_renewer, "login_due", lambda login: False)
        XaiRenewer([(auth, "grok")]).renew()
        written = xai_renewer.datetime.fromisoformat(_entry(auth)["expires_at"]).timestamp()
        assert abs(written - (exchanged + 3600)) < 5

    def test_is_not_added_where_missing(self, tmp_path, monkeypatch):
        auth = tmp_path / "auth.json"
        auth.write_text(json.dumps({SCOPE: {"key": _jwt(1), "refresh_token": "g-old"}}))
        _endpoint(monkeypatch)
        XaiRenewer([(auth, "grok")]).renew()
        assert "expires_at" not in _entry(auth)

    def test_other_entries_survive(self, tmp_path, monkeypatch):
        auth = _grok(tmp_path / "auth.json", extra="kept")
        _endpoint(monkeypatch)
        XaiRenewer([(auth, "grok")]).renew()
        data = json.loads(auth.read_text(encoding="utf-8"))
        assert data["cursor::session"] == CURSOR
        assert data[SCOPE]["extra"] == "kept"


class TestPermissions:
    @pytest.mark.skipif(sys.platform == "win32", reason="POSIX modes")
    @pytest.mark.parametrize("mode", [0o600, 0o640])
    def test_mode_survives_the_replace(self, tmp_path, monkeypatch, mode):
        auth = _grok(tmp_path / "auth.json")
        auth.chmod(mode)
        _endpoint(monkeypatch)
        XaiRenewer([(auth, "grok")]).renew()
        assert auth.stat().st_mode & 0o777 == mode

    @pytest.mark.skipif(sys.platform != "win32", reason="Windows access lists")
    def test_access_list_survives_the_replace(self, tmp_path, monkeypatch):
        auth = _grok(tmp_path / "auth.json")
        inherited = win_acl.dacl_sddl(auth)
        assert win_acl.restrict_to_owner(auth)
        restricted = win_acl.dacl_sddl(auth)
        assert restricted != inherited
        _endpoint(monkeypatch)
        assert XaiRenewer([(auth, "grok")]).renew() is True
        assert _entry(auth)["refresh_token"] == NEW_REFRESH
        assert win_acl.dacl_sddl(auth) == restricted

    def test_access_list_that_cannot_be_copied_fails_the_write(self, tmp_path, monkeypatch):
        auth = _grok(tmp_path / "auth.json")
        before = auth.read_bytes()
        _endpoint(monkeypatch)
        monkeypatch.setattr(win_acl, "copy_dacl", lambda source, dest: False)
        assert XaiRenewer([(auth, "grok")]).renew() is False
        assert auth.read_bytes() == before
        assert not list(tmp_path.glob(".auth-*"))
        assert len(_records()) == 1
