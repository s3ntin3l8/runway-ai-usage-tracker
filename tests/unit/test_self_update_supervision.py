"""systemd and supervised-relaunch tests. Moved from test_self_update.py."""

import pathlib

import pytest

from scripts.sidecar_pkg import self_update
from tests.unit._self_update_helpers import (
    _no_real_systemd_probe,  # noqa: F401
)

pytestmark = pytest.mark.usefixtures("_no_real_systemd_probe")


class TestRetiredRuntimeHandOff:
    def test_execve_env_names_the_runtime_being_abandoned(self, monkeypatch, tmp_path):
        runtime = tmp_path / "_MEIabc123"
        runtime.mkdir()
        monkeypatch.setattr(self_update.sys, "frozen", True, raising=False)
        monkeypatch.setattr(self_update.sys, "_MEIPASS", str(runtime), raising=False)
        monkeypatch.setattr(self_update, "_release_lock", lambda: None)
        seen: dict = {}
        monkeypatch.setattr(self_update.os, "execve", lambda p, a, e: seen.update(env=e))
        self_update._relaunch_posix("cli", tmp_path / "x")
        assert seen["env"]["RUNWAY_RETIRED_MEIPASS"] == str(runtime)

    def test_the_tray_spawn_does_not_hand_off_a_runtime(self, monkeypatch, tmp_path):
        runtime = tmp_path / "_MEIabc123"
        runtime.mkdir()
        monkeypatch.setattr(self_update.sys, "frozen", True, raising=False)
        monkeypatch.setattr(self_update.sys, "_MEIPASS", str(runtime), raising=False)
        monkeypatch.setattr(self_update.sys, "platform", "linux")
        monkeypatch.setattr(self_update, "_release_lock", lambda: None)
        seen: dict = {}
        monkeypatch.setattr(self_update.subprocess, "Popen", lambda *a, **k: seen.update(k))
        monkeypatch.setattr(self_update.os, "_exit", lambda code: None)
        self_update._relaunch_posix("tray", tmp_path / "tray")
        assert "RUNWAY_RETIRED_MEIPASS" not in seen["env"]


OWN_CMDLINE = b"/opt/runway-sidecar/runway-sidecar-cli\0--daemon\0"

SERVICE_CGROUP = "0::/system.slice/runway-sidecar.service\n"

USER_CGROUP = "0::/user.slice/user-1000.slice/user@1000.service/app.slice/runway.service\n"


class TestSystemdSupervision:
    """Exit for systemd only when it is demonstrably our direct supervisor."""

    @pytest.fixture
    def probe(self, monkeypatch, tmp_path):
        monkeypatch.setattr(self_update.sys, "platform", "linux")
        monkeypatch.setenv("INVOCATION_ID", "abc")
        monkeypatch.setattr(self_update.os, "getppid", lambda: 4242)
        cgroup = tmp_path / "cgroup"
        cgroup.write_text(SERVICE_CGROUP)
        real_path = self_update.pathlib.Path
        proc_root = tmp_path / "proc"
        (proc_root / "self").mkdir(parents=True)
        (proc_root / "self" / "cmdline").write_bytes(OWN_CMDLINE)

        def fake_path(p):
            if str(p) == "/proc/self/cgroup":
                return cgroup
            if str(p).startswith("/proc/"):
                return real_path(proc_root / str(p)[len("/proc/") :])
            return real_path(p)

        monkeypatch.setattr(self_update.pathlib, "Path", fake_path)
        calls: list[list[str]] = []

        def add_proc(pid, ppid, cmdline=OWN_CMDLINE, comm="runway-sidecar-cli"):
            (proc_root / str(pid)).mkdir(exist_ok=True)
            (proc_root / str(pid) / "cmdline").write_bytes(cmdline)
            (proc_root / str(pid) / "stat").write_text(f"{pid} ({comm}) S {ppid} 1 1 0 -1\n")

        def configure(*, main_pid="4242", restart="always", returncode=0, raises=None, cg=None):
            if cg is not None:
                cgroup.write_text(cg)

            def run(cmd, **kwargs):
                calls.append(cmd)
                assert kwargs["timeout"] == self_update._SYSTEMCTL_TIMEOUT_S
                if raises:
                    raise raises
                out = f"MainPID={main_pid}\nRestart={restart}\n"
                return self_update.subprocess.CompletedProcess(cmd, returncode, out, "")

            monkeypatch.setattr(self_update.subprocess, "run", run)
            return calls

        configure.proc = add_proc  # type: ignore[attr-defined]
        return configure

    def test_restart_always_exits_zero(self, probe):
        probe(restart="always")
        assert self_update._systemd_restart_exit_code() == 0

    def test_restart_on_failure_exits_nonzero(self, probe):
        probe(restart="on-failure")
        assert self_update._systemd_restart_exit_code() == 75

    def test_a_policy_that_does_not_respawn_falls_back(self, probe):
        probe(restart="no")
        assert self_update._systemd_restart_exit_code() is None

    def test_invocation_id_without_matching_main_pid_falls_back(self, probe):
        """Started from a shell inside some other service: exiting would just kill us."""
        probe(main_pid="999", restart="always")
        assert self_update._systemd_restart_exit_code() is None

    def test_a_chain_nested_by_earlier_execve_updates_exits(self, probe):
        """MainPID -> stale bootloader -> us: what every pre-#570 update left behind."""
        probe(main_pid="4000")
        probe.proc(4242, 4100)
        probe.proc(4100, 4000)
        assert self_update._systemd_restart_exit_code() == 0

    def test_a_comm_with_parentheses_does_not_break_the_walk(self, probe):
        probe(main_pid="4000")
        probe.proc(4242, 4000, comm="a) S 1 (b")
        assert self_update._systemd_restart_exit_code() == 0

    def test_a_foreign_process_in_the_chain_falls_back(self, probe):
        """A wrapper between us and MainPID: our exit might not end the unit."""
        probe(main_pid="4000")
        probe.proc(4242, 4000, cmdline=b"/bin/sh\0-c\0wrapper\0")
        assert self_update._systemd_restart_exit_code() is None

    def test_a_chain_that_never_reaches_main_pid_falls_back(self, probe):
        probe(main_pid="4000")
        probe.proc(4242, 1)
        assert self_update._systemd_restart_exit_code() is None

    def test_an_unreadable_proc_entry_falls_back(self, probe):
        probe(main_pid="4000")
        probe.proc(4242, 4100)  # 4100 has no /proc entry
        assert self_update._systemd_restart_exit_code() is None

    def test_a_cyclic_chain_is_capped(self, probe):
        probe(main_pid="4000")
        probe.proc(4242, 4100)
        probe.proc(4100, 4242)
        assert self_update._systemd_restart_exit_code() is None

    def test_a_malformed_stat_falls_back(self, probe):
        probe(main_pid="4000")
        probe.proc(4242, 4000)
        (self_update.pathlib.Path("/proc/4242/stat")).write_text("garbage")
        assert self_update._systemd_restart_exit_code() is None

    def test_no_invocation_id_never_probes(self, probe, monkeypatch):
        calls = probe()
        monkeypatch.delenv("INVOCATION_ID")
        assert self_update._systemd_restart_exit_code() is None
        assert calls == []

    @pytest.mark.parametrize(
        "raises",
        [
            OSError("no systemctl"),
            self_update.subprocess.TimeoutExpired("systemctl", 5),
        ],
    )
    def test_a_failing_probe_falls_back(self, probe, raises):
        probe(raises=raises)
        assert self_update._systemd_restart_exit_code() is None

    def test_a_failing_systemctl_falls_back(self, probe):
        probe(returncode=1)
        assert self_update._systemd_restart_exit_code() is None

    def test_a_non_service_cgroup_falls_back(self, probe):
        calls = probe(cg="0::/user.slice/session-3.scope\n")
        assert self_update._systemd_restart_exit_code() is None
        assert calls == []

    def test_a_user_manager_service_is_queried_with_user(self, probe):
        calls = probe(cg=USER_CGROUP)
        assert self_update._systemd_restart_exit_code() == 0
        assert calls[0][:3] == ["systemctl", "--user", "show"]
        assert calls[0][-1] == "runway.service"

    def test_a_system_service_is_not_queried_with_user(self, probe):
        calls = probe()
        self_update._systemd_restart_exit_code()
        assert calls[0][:2] == ["systemctl", "show"]
        assert calls[0][-1] == "runway-sidecar.service"

    def test_non_linux_never_probes(self, probe, monkeypatch):
        calls = probe()
        monkeypatch.setattr(self_update.sys, "platform", "darwin")
        assert self_update._systemd_restart_exit_code() is None
        assert calls == []


class TestSupervisedRelaunch:
    def test_exits_for_systemd_after_lock_hooks_and_cleanup(self, monkeypatch, tmp_path):
        calls: list = []
        monkeypatch.setattr(self_update, "_PRE_EXEC_HOOKS", [])
        self_update.register_pre_exec_hook(lambda: calls.append("hook"))
        monkeypatch.setattr(self_update, "_systemd_restart_exit_code", lambda: 0)
        monkeypatch.setattr(self_update, "_release_lock", lambda: calls.append("lock"))
        monkeypatch.setattr(self_update.os, "_exit", lambda code: calls.append(("exit", code)))
        monkeypatch.setattr(self_update.os, "execve", lambda *a: calls.append("execve"))
        self_update._relaunch_posix("cli", tmp_path / "x", cleanup=lambda: calls.append("clean"))
        assert calls[:3] == ["lock", "hook", "clean"]
        assert ("exit", 0) in calls
        assert "execve" not in calls

    def test_falls_back_to_execve_without_a_supervisor(self, monkeypatch, tmp_path):
        calls: list = []
        monkeypatch.setattr(self_update, "_PRE_EXEC_HOOKS", [])
        monkeypatch.setattr(self_update, "_systemd_restart_exit_code", lambda: None)
        monkeypatch.setattr(self_update, "_release_lock", lambda: None)
        monkeypatch.setattr(self_update.os, "_exit", lambda code: calls.append("exit"))
        monkeypatch.setattr(self_update.os, "execve", lambda *a: calls.append("execve"))
        self_update._relaunch_posix("cli", tmp_path / "x")
        assert calls == ["execve"]


class TestRecoverStrandedRollback:
    @pytest.fixture
    def install(self, monkeypatch, tmp_path):
        exe = tmp_path / "runway-sidecar-cli"
        exe.write_bytes(b"current")
        monkeypatch.setattr(self_update, "_is_frozen", lambda: True)
        monkeypatch.setattr(self_update, "_install_path", lambda: exe)
        return exe

    @staticmethod
    def _age(path: pathlib.Path) -> float:
        # ctime cannot be set; judge "old enough" by moving the clock instead.
        return path.lstat().st_ctime + 3600

    def test_restores_the_backup_when_previous_is_missing(self, install):
        stranded = install.with_name(install.name + ".rollback")
        stranded.write_bytes(b"backup")
        self_update.recover_stranded_rollback(now=self._age(stranded))
        assert not stranded.exists()
        assert install.with_name(install.name + ".previous").read_bytes() == b"backup"

    def test_drops_the_duplicate_when_previous_exists(self, install):
        stranded = install.with_name(install.name + ".rollback")
        stranded.write_bytes(b"dup")
        previous = install.with_name(install.name + ".previous")
        previous.write_bytes(b"keep")
        assert self_update.recover_stranded_rollback(now=self._age(stranded)) == 3
        assert not stranded.exists()
        assert previous.read_bytes() == b"keep"

    def test_leaves_a_rollback_that_may_still_be_running(self, install):
        stranded = install.with_name(install.name + ".rollback")
        stranded.write_bytes(b"backup")
        self_update.recover_stranded_rollback()
        assert stranded.exists()

    def test_noop_when_nothing_is_stranded(self, install):
        assert self_update.recover_stranded_rollback() == 0

    def test_noop_when_not_frozen(self, install, monkeypatch):
        monkeypatch.setattr(self_update, "_is_frozen", lambda: False)
        stranded = install.with_name(install.name + ".rollback")
        stranded.write_bytes(b"backup")
        self_update.recover_stranded_rollback(now=self._age(stranded))
        assert stranded.exists()
