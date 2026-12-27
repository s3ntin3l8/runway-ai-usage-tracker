"""The sidecar PID lock tells a recycled PID from a live sidecar (#829).

``sidecar.pid`` stays a bare PID; the companion ``sidecar.pid.id`` records the
holder's PID and process start token. A live PID blocks start-up unless the
companion proves it now belongs to a different process.
"""

from __future__ import annotations

import ctypes
import os
import struct
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts import sidecar
from scripts.sidecar_pkg import pid_http
from scripts.sidecar_pkg import runtime_cleanup as rc

OTHER_PID = 999_999  # never our PID; liveness is patched per test
OUR_TOKEN = "boot:our-token"


@pytest.fixture
def lock(tmp_path, monkeypatch):
    """Point the lock at ``tmp_path`` and give our own process a fixed token."""
    pid_file = tmp_path / "sidecar.pid"
    monkeypatch.setattr(sidecar, "get_pid_file_path", lambda: pid_file)
    monkeypatch.setattr(sidecar, "get_hostname", lambda: "host")
    tokens: dict[int, str | None] = {os.getpid(): OUR_TOKEN}
    monkeypatch.setattr(sidecar, "_process_start_token", lambda pid: tokens.get(pid))
    yield SimpleNamespace(pid=pid_file, id=tmp_path / "sidecar.pid.id", tokens=tokens)
    sidecar.remove_pid_file()


def _stale_lock(lock, *, companion: str | None) -> None:
    lock.pid.write_text(str(OTHER_PID))
    if companion is not None:
        lock.id.write_text(companion)


def _assert_ours(lock) -> None:
    assert lock.pid.read_text().strip() == str(os.getpid())
    assert lock.id.read_text().splitlines() == [str(os.getpid()), OUR_TOKEN]


class TestLiveHolder:
    def test_a_recycled_pid_is_reclaimed(self, lock, monkeypatch, caplog):
        monkeypatch.setattr(sidecar, "_pid_is_alive", lambda pid: True)
        lock.tokens[OTHER_PID] = "boot:unrelated-process"
        _stale_lock(lock, companion=f"{OTHER_PID}\nboot:dead-sidecar\n")
        assert sidecar.write_pid_file() is True
        _assert_ours(lock)
        assert "recycled" in caplog.text

    def test_a_matching_token_holds_the_lock(self, lock, monkeypatch):
        monkeypatch.setattr(sidecar, "_pid_is_alive", lambda pid: True)
        lock.tokens[OTHER_PID] = "boot:live-sidecar"
        _stale_lock(lock, companion=f"{OTHER_PID}\nboot:live-sidecar\n")
        assert sidecar.write_pid_file() is False
        assert lock.pid.read_text().strip() == str(OTHER_PID)
        assert lock.id.read_text().splitlines() == [str(OTHER_PID), "boot:live-sidecar"]

    def test_no_companion_holds_the_lock(self, lock, monkeypatch):
        """A lock written by an older sidecar keeps today's behaviour."""
        monkeypatch.setattr(sidecar, "_pid_is_alive", lambda pid: True)
        lock.tokens[OTHER_PID] = "boot:anything"
        _stale_lock(lock, companion=None)
        assert sidecar.write_pid_file() is False
        assert lock.pid.read_text().strip() == str(OTHER_PID)

    def test_an_unreadable_token_holds_the_lock(self, lock, monkeypatch):
        monkeypatch.setattr(sidecar, "_pid_is_alive", lambda pid: True)
        lock.tokens[OTHER_PID] = None
        _stale_lock(lock, companion=f"{OTHER_PID}\nboot:dead-sidecar\n")
        assert sidecar.write_pid_file() is False
        assert lock.pid.read_text().strip() == str(OTHER_PID)

    @pytest.mark.parametrize(
        "companion",
        [
            "",  # empty
            "boot:dead-sidecar\n",  # no PID line
            f"{OTHER_PID}\n\n",  # empty token
            "12345\nboot:dead-sidecar\n",  # left behind by another holder
            f"{OTHER_PID}\nboot:dead-sidecar\nextra\n",  # not our format
        ],
    )
    def test_a_companion_that_does_not_prove_recycling_holds_the_lock(
        self, lock, monkeypatch, companion
    ):
        monkeypatch.setattr(sidecar, "_pid_is_alive", lambda pid: True)
        lock.tokens[OTHER_PID] = "boot:unrelated-process"
        _stale_lock(lock, companion=companion)
        assert sidecar.write_pid_file() is False
        assert lock.pid.read_text().strip() == str(OTHER_PID)

    def test_an_unreadable_companion_holds_the_lock(self, lock, monkeypatch):
        monkeypatch.setattr(sidecar, "_pid_is_alive", lambda pid: True)
        lock.tokens[OTHER_PID] = "boot:unrelated-process"
        _stale_lock(lock, companion=None)
        lock.id.mkdir()  # reading a directory raises OSError
        assert sidecar.write_pid_file() is False
        assert lock.pid.read_text().strip() == str(OTHER_PID)

    def test_the_holder_is_refused_by_a_second_instance(self, lock, monkeypatch):
        """End to end: the first instance's own companion keeps the second out."""
        monkeypatch.setattr(sidecar, "_pid_is_alive", lambda pid: True)
        lock.tokens[OTHER_PID] = "boot:first-instance"
        with monkeypatch.context() as m:
            m.setattr(sidecar.os, "getpid", lambda: OTHER_PID)
            assert sidecar.write_pid_file() is True
        assert lock.id.read_text().splitlines() == [str(OTHER_PID), "boot:first-instance"]
        assert sidecar.write_pid_file() is False

    @pytest.mark.parametrize(
        ("companion", "token", "reason"),
        [
            (None, "boot:anything", "no companion file"),
            ("12345\nboot:x\n", "boot:anything", "does not describe this PID"),
            (f"{OTHER_PID}\nboot:x\n", None, "unreadable"),
            (f"{OTHER_PID}\nboot:x\n", "boot:x", "matches the lock holder"),
        ],
    )
    def test_a_held_lock_logs_why(self, lock, monkeypatch, caplog, companion, token, reason):
        """A support log tells a real second sidecar from an unprovable stale lock."""
        caplog.set_level("INFO")
        monkeypatch.setattr(sidecar, "_pid_is_alive", lambda pid: True)
        lock.tokens[OTHER_PID] = token
        _stale_lock(lock, companion=companion)
        assert sidecar.write_pid_file() is False
        assert "Sidecar lock held: " in caplog.text
        assert reason in caplog.text


class TestDeadOrCorrupt:
    def test_a_dead_pid_is_reclaimed(self, lock, monkeypatch):
        monkeypatch.setattr(sidecar, "_pid_is_alive", lambda pid: False)
        _stale_lock(lock, companion=f"{OTHER_PID}\nboot:dead-sidecar\n")
        assert sidecar.write_pid_file() is True
        _assert_ours(lock)

    def test_a_dead_pid_without_companion_is_reclaimed(self, lock, monkeypatch):
        monkeypatch.setattr(sidecar, "_pid_is_alive", lambda pid: False)
        _stale_lock(lock, companion=None)
        assert sidecar.write_pid_file() is True
        _assert_ours(lock)

    def test_a_corrupt_pid_file_is_reclaimed(self, lock, monkeypatch):
        monkeypatch.setattr(sidecar, "_pid_is_alive", lambda pid: True)
        lock.pid.write_text("not-a-pid")
        assert sidecar.write_pid_file() is True
        _assert_ours(lock)

    def test_a_lock_replaced_by_a_concurrent_starter_is_not_deleted(self, lock, monkeypatch):
        """Two starters judged the same stale lock; the loser must not unlink the winner's."""
        winner = OTHER_PID + 1
        lock.tokens[winner] = "boot:winner"
        judged: list[int] = []

        def alive(pid):
            judged.append(pid)
            if pid == OTHER_PID:
                # The winner reclaims the dead lock between our liveness check and unlink.
                lock.pid.write_text(str(winner))
                lock.id.write_text(f"{winner}\nboot:winner\n")
                return False
            return True

        monkeypatch.setattr(sidecar, "_pid_is_alive", alive)
        _stale_lock(lock, companion=None)
        assert sidecar.write_pid_file() is False
        assert judged == [OTHER_PID, winner]
        assert lock.pid.read_text().strip() == str(winner)
        assert lock.id.read_text().splitlines() == [str(winner), "boot:winner"]


class TestEmptyLock:
    """A starter creates the lock before it writes its PID into it."""

    def test_a_fresh_empty_lock_is_waited_on_until_the_holder_writes(self, lock, monkeypatch):
        monkeypatch.setattr(sidecar, "_pid_is_alive", lambda pid: True)
        lock.pid.touch()
        monkeypatch.setattr(pid_http.time, "sleep", lambda _: lock.pid.write_text(str(OTHER_PID)))
        assert sidecar.write_pid_file() is False
        assert lock.pid.read_text() == str(OTHER_PID)

    def test_an_empty_lock_that_ages_out_is_reclaimed(self, lock, monkeypatch):
        lock.pid.touch()
        waits: list[float] = []

        def age(seconds):
            waits.append(seconds)
            os.utime(lock.pid, (0, 0))

        monkeypatch.setattr(pid_http.time, "sleep", age)
        assert sidecar.write_pid_file() is True
        assert len(waits) == 1
        _assert_ours(lock)

    @pytest.mark.parametrize("offset", [-60, 3600], ids=["old", "far-future"])
    def test_an_empty_lock_outside_the_grace_period_is_reclaimed_at_once(
        self, lock, monkeypatch, offset
    ):
        lock.pid.touch()
        stamp = time.time() + offset
        os.utime(lock.pid, (stamp, stamp))
        monkeypatch.setattr(pid_http.time, "sleep", lambda _: pytest.fail("waited"))
        assert sidecar.write_pid_file() is True
        _assert_ours(lock)

    def test_a_lock_removed_while_being_read_is_claimed(self, lock, monkeypatch):
        """The holder exits between our failed create and our read."""
        lock.pid.touch()
        read_text = Path.read_text
        removed: list[Path] = []

        def vanish(path, *args, **kwargs):
            if path == lock.pid and not removed:
                removed.append(path)
                path.unlink()
            return read_text(path, *args, **kwargs)

        monkeypatch.setattr(Path, "read_text", vanish)
        monkeypatch.setattr(pid_http.time, "sleep", lambda _: pytest.fail("waited"))
        assert sidecar.write_pid_file() is True
        assert removed == [lock.pid]
        _assert_ours(lock)


class TestCompanionFile:
    def test_a_fresh_lock_writes_both_files(self, lock):
        assert sidecar.write_pid_file() is True
        _assert_ours(lock)
        assert not list(lock.id.parent.glob("*.tmp"))

    @pytest.mark.skipif(os.name == "nt", reason="POSIX permission bits")
    def test_the_companion_is_owner_only(self, lock):
        assert sidecar.write_pid_file() is True
        assert lock.id.stat().st_mode & 0o777 == 0o600

    def test_no_token_leaves_no_companion(self, lock):
        lock.tokens[os.getpid()] = None
        lock.id.write_text(f"{os.getpid()}\nboot:stale\n")
        assert sidecar.write_pid_file() is True
        assert lock.pid.read_text().strip() == str(os.getpid())
        assert not lock.id.exists()

    def test_our_own_pid_rewrites_both_files(self, lock):
        """A self-update re-exec keeps the PID and the start token."""
        lock.pid.write_text(str(os.getpid()))
        lock.id.write_text(f"{os.getpid()}\nboot:outdated\n")
        assert sidecar.write_pid_file() is True
        _assert_ours(lock)

    def test_remove_pid_file_removes_both_files(self, lock):
        assert sidecar.write_pid_file() is True
        sidecar.remove_pid_file()
        assert not lock.pid.exists()
        assert not lock.id.exists()

    def test_the_pre_exec_round_trip_restores_both_files(self, lock):
        """``register_pre_exec_hook(remove_pid_file, on_failure=write_pid_file)``."""
        assert sidecar.write_pid_file() is True
        sidecar.remove_pid_file()
        assert sidecar.write_pid_file() is True
        _assert_ours(lock)


class TestLinuxStartToken:
    def _stat(self, comm: str, starttime: int) -> str:
        # Fields 3..21 are filler; field 22 is starttime.
        rest = " ".join(["S"] + [str(n) for n in range(4, 22)] + [str(starttime), "0", "0"])
        return f"4242 ({comm}) {rest}\n"

    @pytest.mark.parametrize("comm", ["python", "a b c", "evil) 1 2 (x", "))"])
    def test_the_command_name_cannot_shift_the_fields(self, monkeypatch, comm):
        files = {
            "/proc/sys/kernel/random/boot_id": "boot-uuid\n",
            "/proc/4242/stat": self._stat(comm, 777),
        }
        monkeypatch.setattr(rc.pathlib.Path, "read_text", lambda self: files[self.as_posix()])
        assert rc._linux_start_token(4242) == "boot-uuid:777"

    def test_a_truncated_stat_reads_as_none(self, monkeypatch):
        files = {
            "/proc/sys/kernel/random/boot_id": "boot-uuid\n",
            "/proc/4242/stat": "4242 (python) S 1 2\n",
        }
        monkeypatch.setattr(rc.pathlib.Path, "read_text", lambda self: files[self.as_posix()])
        assert rc._linux_start_token(4242) is None

    def test_a_vanished_process_reads_as_none(self, monkeypatch):
        monkeypatch.setattr(sys, "platform", "linux")

        def missing(self):
            raise FileNotFoundError(str(self))

        monkeypatch.setattr(rc.pathlib.Path, "read_text", missing)
        assert rc.process_start_token(4242) is None

    @pytest.mark.skipif(sys.platform != "linux", reason="reads /proc")
    def test_the_real_token_is_stable_and_differs_for_a_child(self):
        ours = rc.process_start_token(os.getpid())
        assert ours is not None
        assert rc.process_start_token(os.getpid()) == ours
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(5)"])
        try:
            theirs = rc.process_start_token(child.pid)
        finally:
            child.kill()
            child.wait()
        assert theirs is not None
        assert theirs != ours


KINFO_PROC_SIZE = 648  # sizeof(struct kinfo_proc) on 64-bit macOS today


class TestDarwinStartToken:
    @staticmethod
    def _kinfo(tv_sec: int, tv_usec: int, size: int = KINFO_PROC_SIZE) -> bytes:
        raw = bytearray(size)
        struct.pack_into("=qi", raw, 0, tv_sec, tv_usec)
        return bytes(raw)

    def _fake_libc(
        self, monkeypatch, *, result: int = 0, size_result: int = 0, payload: bytes = b""
    ):
        """A kernel that reports ``len(payload)`` as the struct size, then returns it."""
        calls: list[list[int]] = []

        def sysctl(mib, n, buf, size_p, newp, newlen):
            calls.append(list(mib)[:n])
            if buf is None:  # the size query
                size_p._obj.value = len(payload)
                return size_result
            assert size_p._obj.value == len(payload)  # the buffer was sized by the query
            ctypes.memmove(buf, payload, len(payload))
            return result

        libc = SimpleNamespace(sysctl=sysctl)
        monkeypatch.setattr(rc, "_darwin_libc", lambda: libc)
        monkeypatch.setattr(sys, "platform", "darwin")
        return calls

    def test_the_start_time_is_read_from_kinfo_proc(self, monkeypatch):
        calls = self._fake_libc(monkeypatch, payload=self._kinfo(1_700_000_000, 42))
        assert rc.process_start_token(4242) == "1700000000.000042"
        # CTL_KERN, KERN_PROC, KERN_PROC_PID, pid: once for the size, once for the data
        assert calls == [[1, 14, 1, 4242]] * 2

    def test_a_kinfo_proc_of_another_size_is_still_read(self, monkeypatch):
        """The struct size comes from the kernel, so a layout change keeps working."""
        self._fake_libc(monkeypatch, payload=self._kinfo(1_700_000_000, 42, size=700))
        assert rc.process_start_token(4242) == "1700000000.000042"

    def test_a_failed_size_query_reads_as_none(self, monkeypatch):
        self._fake_libc(monkeypatch, size_result=-1, payload=self._kinfo(1_700_000_000, 42))
        assert rc.process_start_token(4242) is None

    def test_a_missing_process_reads_as_none(self, monkeypatch):
        self._fake_libc(monkeypatch, payload=b"")  # sysctl succeeds with size 0
        assert rc.process_start_token(4242) is None

    def test_a_failed_sysctl_reads_as_none(self, monkeypatch):
        self._fake_libc(monkeypatch, result=-1, payload=self._kinfo(1_700_000_000, 42))
        assert rc.process_start_token(4242) is None

    @pytest.mark.parametrize(
        "raw",
        [
            b"\0" * 8,
            b"\0" * KINFO_PROC_SIZE,
        ],
        ids=["short-read", "zero-start-time"],
    )
    def test_implausible_kinfo_reads_as_none(self, raw):
        assert rc._parse_darwin_kinfo(raw) is None

    def test_an_out_of_range_usec_reads_as_none(self):
        assert rc._parse_darwin_kinfo(self._kinfo(1_700_000_000, 1_000_000)) is None


class TestWindowsStartToken:
    def _fake_kernel(self, monkeypatch, *, handle, ok=1, low=0, high=0):
        closed: list[object] = []

        def get_process_times(h, creation, exit_, kernel, user):
            creation._obj.dwLowDateTime = low
            creation._obj.dwHighDateTime = high
            return ok

        def close(h):
            closed.append(h)
            return 1

        kernel = SimpleNamespace(
            OpenProcess=lambda *a: handle,
            GetProcessTimes=get_process_times,
            CloseHandle=close,
        )
        monkeypatch.setattr(ctypes, "WinDLL", lambda *a, **kw: kernel, raising=False)
        monkeypatch.setattr(sys, "platform", "win32")
        return closed

    def test_the_creation_filetime_is_the_token(self, monkeypatch):
        closed = self._fake_kernel(monkeypatch, handle=7, low=0x89ABCDEF, high=0x01D9F00D)
        assert rc.process_start_token(4242) == str((0x01D9F00D << 32) | 0x89ABCDEF)
        assert closed == [7]

    def test_a_failed_query_reads_as_none_and_closes_the_handle(self, monkeypatch):
        closed = self._fake_kernel(monkeypatch, handle=7, ok=0)
        assert rc.process_start_token(4242) is None
        assert closed == [7]

    def test_a_zero_creation_time_reads_as_none(self, monkeypatch):
        closed = self._fake_kernel(monkeypatch, handle=7)
        assert rc.process_start_token(4242) is None
        assert closed == [7]

    def test_an_unopenable_process_reads_as_none(self, monkeypatch):
        closed = self._fake_kernel(monkeypatch, handle=None)
        assert rc.process_start_token(4242) is None
        assert closed == []


def test_an_unknown_platform_reads_as_none(monkeypatch):
    monkeypatch.setattr(sys, "platform", "sunos5")
    assert rc.process_start_token(os.getpid()) is None
