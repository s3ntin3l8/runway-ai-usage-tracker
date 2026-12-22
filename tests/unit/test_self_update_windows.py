"""Windows self-update tests. Moved from test_self_update.py."""

import hashlib
import os
import pathlib

import pytest

from scripts.sidecar_pkg import self_update
from tests.unit._self_update_helpers import (
    _no_real_systemd_probe,  # noqa: F401
)

pytestmark = pytest.mark.usefixtures("_no_real_systemd_probe")


class TestWindowsSwapScript:
    def _script(self, **kw):
        base = pathlib.PureWindowsPath(r"C:\Users\u\AppData\Local\Programs\Runway Sidecar")
        return self_update._windows_swap_script(
            4242,
            base / "RunwaySidecar.exe",
            base / "RunwaySidecar.new.exe",
            base / "RunwaySidecar.exe.previous",
            previous_version_path=self_update._previous_version_path,
            version_suffix=self_update._VERSION_SUFFIX,
            windows_transaction_path=self_update._windows_transaction_path,
            uninstall_key=self_update._WIN_UNINSTALL_KEY,
            **kw,
        )

    def test_keeps_previous_and_refreshes_display_version(self):
        script = self._script(restart=True, display_version="2.13.0")
        assert 'move /Y "' in script and 'RunwaySidecar.exe.previous" >NUL 2>&1' in script
        assert "reg query" in script
        assert '/v DisplayVersion /t REG_SZ /d "2.13.0" /f' in script
        # Only touches the installer's key, and only if it exists (portable
        # installs have none): query guards the add.
        assert "Uninstall\\Runway Sidecar" in script
        assert script.index("reg query") < script.index("reg add")
        assert 'start "" "' in script

    def test_no_registry_write_without_version(self):
        script = self._script(restart=False, display_version=None)
        assert "reg " not in script
        assert "rem no relaunch" in script

    def test_failed_replace_restores_backup(self):
        script = self._script(restart=True, display_version="2.13.0")
        recovery = script[script.index(":restore_previous") : script.index(":restore_failed")]
        assert "del " not in recovery
        assert "if not exist" in recovery
        assert (
            'move /Y "C:\\Users\\u\\AppData\\Local\\Programs\\Runway Sidecar\\RunwaySidecar.exe.previous"'
            in recovery
        )
        assert "if errorlevel 1 goto restore_failed" in recovery
        restore_failure = script[script.index(":restore_failed") : script.index(":swap_failed")]
        assert "Failed to restore previous sidecar from backup" in restore_failure
        failure_branch = script[script.index(":swap_failed") :]
        assert "if exist" in failure_branch and 'start "" "' in failure_branch
        assert "exit /b 1" in failure_branch

    def test_logs_swap_result_and_checks_each_move(self):
        script = self._script(restart=True, display_version="2.13.0")
        assert 'set "LOG=%~dp0runway-self-update.log"' in script
        assert "if %wait_attempts% GEQ 120 goto move_failed" in script
        assert "if errorlevel 1 goto restore_previous" in script
        assert "if errorlevel 1 goto restore_failed" in script
        assert "Failed to restore previous sidecar from backup" in script
        assert "Installed updated sidecar" in script
        assert "locked after %wait_attempts% move attempts" in script
        assert 'tasklist /FI "IMAGENAME eq RunwaySidecar.exe" >>"%LOG%" 2>&1' in script
        assert script.index(":move_failed") < script.index(":swap_failed")
        assert 'del "%~f0"\r\nexit /b 1' in script
        assert "Relaunch requested" not in script
        assert script.index('set "LOG=%~dp0runway-self-update.log"') < script.index("echo [")
        assert 'Self-update helper started.>"%LOG%"' in script
        assert script.index('Self-update helper started.>"%LOG%"') < script.index(
            "Waiting for sidecar PID"
        )

    def test_relaunch_uses_fresh_onefile_runtime_after_parent_releases_exe(self):
        script = self._script(restart=True, display_version=None)
        assert script.index('set "PYINSTALLER_RESET_ENVIRONMENT=1"') < script.index('start "" "')
        assert script.index(":move_original") < script.index(":install_new")
        assert "goto move_original" in script
        assert "timeout /t" not in script

    def test_windows_helper_spawn_failure_is_reported(self, tmp_path, monkeypatch, caplog):
        helper = tmp_path / "runway-self-update.bat"
        incoming = tmp_path / "RunwaySidecar.new.exe"
        incoming.write_bytes(b"staged update")

        def fail_spawn(*_args, **_kwargs):
            raise OSError("cmd.exe unavailable")

        monkeypatch.setattr(self_update.subprocess, "Popen", fail_spawn)
        assert (
            self_update._apply_windows(
                tmp_path / "RunwaySidecar.exe",
                incoming,
                restart=False,
            )
            is False
        )
        assert not helper.exists()
        assert not incoming.exists()
        assert "Could not start Windows self-update helper" in caplog.text
        assert "cmd.exe unavailable" in caplog.text

    def test_windows_helper_launch_quotes_path_and_hides_console(self, tmp_path, monkeypatch):
        install_dir = tmp_path / "Runway Sidecar"
        install_dir.mkdir()
        install = install_dir / "RunwaySidecar.exe"
        incoming = install_dir / "RunwaySidecar.new.exe"
        calls = []
        monkeypatch.setattr(self_update.subprocess, "Popen", lambda *a, **kw: calls.append((a, kw)))

        assert self_update._apply_windows(install, incoming, restart=False)
        (args, kwargs) = calls[0]
        command_processor = (
            pathlib.Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "cmd.exe"
        )
        # cmd /s strips the outer repair pair while keeping a spaced batch path quoted.
        assert (
            args[0]
            == f'"{command_processor}" /d /s /c ""{install_dir / "runway-self-update.bat"}""'
        )
        assert kwargs["executable"] == str(command_processor)
        assert kwargs["creationflags"] & 0x08000000

    def test_version_label_is_not_committed_before_native_swap(self, tmp_path, monkeypatch):
        install = tmp_path / "RunwaySidecar.exe"
        version = self_update._previous_version_path(install)
        version.write_text("1.0.0\n")
        monkeypatch.setattr(self_update.subprocess, "Popen", lambda *a, **kw: None)
        assert self_update._apply_windows(
            install, tmp_path / "incoming", restart=False, backup_version="2.0.0"
        )
        assert version.read_text().strip() == "1.0.0"
        pending = install.with_name(install.name + ".previous.pending.version")
        assert pending.read_text().strip() == "2.0.0"

    def test_the_pid_lock_is_released_before_the_process_exits(self, tmp_path, monkeypatch):
        """A Windows update ends in os._exit, which skips atexit.

        The single-instance lock therefore has to be released explicitly, or the
        relaunched sidecar reads the outgoing (dead) PID from it, reports
        "another sidecar is already running" and exits.
        """
        from scripts import sidecar

        pid_file = tmp_path / "sidecar.pid"
        monkeypatch.setattr(sidecar, "get_pid_file_path", lambda: pid_file)
        assert sidecar.write_pid_file() is True
        assert pid_file.exists()

        monkeypatch.setattr(self_update, "_PRE_EXEC_HOOKS", [])
        monkeypatch.setattr(self_update.subprocess, "Popen", lambda *a, **kw: None)
        self_update.register_pre_exec_hook(sidecar.remove_pid_file)

        class _ExitError(Exception):
            """Stands in for the process exit the real path performs."""

        def fake_exit(code):
            raise _ExitError(code)

        monkeypatch.setattr(self_update.os, "_exit", fake_exit)
        try:
            with pytest.raises(_ExitError):
                self_update._apply_windows(
                    tmp_path / "RunwaySidecar.exe",
                    tmp_path / "RunwaySidecar.new.exe",
                    restart=True,
                )
            assert not pid_file.exists()
        finally:
            sidecar.remove_pid_file()

    def test_failed_helper_spawn_preserves_rollback_backup(self, tmp_path, monkeypatch):
        install = tmp_path / "RunwaySidecar.exe"
        install.write_bytes(b"current")
        previous = self_update._previous_path(install)
        previous.write_bytes(b"backup")
        self_update._previous_version_path(install).write_text("1.0.0\n")
        monkeypatch.setattr(self_update, "self_update_supported", lambda: True)
        monkeypatch.setattr(self_update, "_install_path", lambda: install)
        monkeypatch.setattr(self_update, "_sidecar_dir", lambda: tmp_path / "config")
        monkeypatch.setattr(self_update.sys, "platform", "win32")

        def fail_spawn(*args, **kwargs):
            raise OSError("fixture spawn failure")

        monkeypatch.setattr(self_update.subprocess, "Popen", fail_spawn)
        assert self_update.rollback("2.0.0", restart=False) is False
        assert install.read_bytes() == b"current"
        assert previous.read_bytes() == b"backup"
        assert self_update.rollback_available() == "1.0.0"
        assert not install.with_name(install.name + ".rollback").exists()

    def test_failed_helper_write_cleanup_does_not_prevent_backup_restore(
        self, tmp_path, monkeypatch
    ):
        install = tmp_path / "RunwaySidecar.exe"
        install.write_bytes(b"current")
        previous = self_update._previous_path(install)
        previous.write_bytes(b"backup")
        self_update._previous_version_path(install).write_text("1.0.0\n")
        monkeypatch.setattr(self_update, "self_update_supported", lambda: True)
        monkeypatch.setattr(self_update, "_install_path", lambda: install)
        monkeypatch.setattr(self_update, "_sidecar_dir", lambda: tmp_path / "config")
        monkeypatch.setattr(self_update.sys, "platform", "win32")
        write = pathlib.Path.write_text
        unlink = pathlib.Path.unlink

        def locked_write(path, *args, **kwargs):
            if path.name == "runway-self-update.bat":
                raise PermissionError("fixture locked helper")
            return write(path, *args, **kwargs)

        def locked_unlink(path, *args, **kwargs):
            if path.name == "runway-self-update.bat":
                raise PermissionError("fixture locked helper")
            return unlink(path, *args, **kwargs)

        monkeypatch.setattr(pathlib.Path, "write_text", locked_write)
        monkeypatch.setattr(pathlib.Path, "unlink", locked_unlink)
        assert self_update.rollback("2.0.0", restart=False) is False
        assert install.read_bytes() == b"current"
        assert previous.read_bytes() == b"backup"
        assert self_update.rollback_available() == "1.0.0"


class TestWindowsTransactionRecovery:
    @pytest.fixture
    def transaction(self, tmp_path, monkeypatch):
        install = tmp_path / "RunwaySidecar.exe"
        install.write_bytes(b"replacement")
        previous = self_update._previous_path(install)
        previous.write_bytes(b"original")
        self_update._previous_version_path(install).write_text("old-backup-version\n")
        record = {
            "original": {
                "sha256": hashlib.sha256(b"original").hexdigest(),
                "version": "original-version",
            },
            "incoming": {
                "sha256": hashlib.sha256(b"replacement").hexdigest(),
                "version": "replacement-version",
            },
            "previous": {
                "sha256": hashlib.sha256(b"old-backup").hexdigest(),
                "version": "old-backup-version",
            },
            "helper_pid": 12345,
        }
        self_update._write_windows_transaction(install, record)
        saved = previous.with_name(previous.name + "_old")
        saved.write_bytes(b"old-backup")
        saved.with_name(saved.name + ".version").write_text("old-backup-version\n")
        monkeypatch.setattr(self_update, "_is_frozen", lambda: True)
        monkeypatch.setattr(self_update, "_is_docker", lambda: False)
        monkeypatch.setattr(self_update, "_install_path", lambda: install)
        monkeypatch.setattr(self_update, "_windows_helper_is_alive", lambda pid: False)
        return install

    @staticmethod
    def age(install):
        return self_update._windows_transaction_path(install).stat().st_mtime + 3600

    @pytest.mark.parametrize("metadata_committed", [False, True])
    def test_recovers_interrupted_commit_and_correct_label(self, transaction, metadata_committed):
        install = transaction
        if metadata_committed:
            self_update._previous_version_path(install).write_text("original-version\n")
        assert self_update.rollback_available() == "original-version"
        self_update.recover_stranded_rollback(now=self.age(install))
        assert install.read_bytes() == b"replacement"
        assert self_update._previous_path(install).read_bytes() == b"original"
        assert self_update.rollback_available() == "original-version"
        assert not self_update._windows_transaction_path(install).exists()
        assert not install.with_name(install.name + ".previous_old").exists()

    def test_recovers_partial_restore_without_losing_prior_backup(self, transaction):
        install = transaction
        install.unlink()
        incoming = install.with_name(install.name + ".new.exe")
        incoming.write_bytes(b"replacement")
        self_update.recover_stranded_rollback(now=self.age(install))
        assert install.read_bytes() == b"original"
        assert self_update._previous_path(install).read_bytes() == b"old-backup"
        assert self_update.rollback_available() == "old-backup-version"
        assert incoming.read_bytes() == b"replacement"

    def test_recovers_interrupted_rollback_staging(self, transaction):
        install = transaction
        install.write_bytes(b"original")
        self_update._previous_path(install).unlink()
        saved = install.with_name(install.name + ".previous_old")
        saved.unlink()
        incoming = install.with_name(install.name + ".rollback")
        incoming.write_bytes(b"old-backup")
        self_update.recover_stranded_rollback(now=self.age(install))
        assert install.read_bytes() == b"original"
        assert self_update._previous_path(install).read_bytes() == b"old-backup"
        assert self_update.rollback_available() == "old-backup-version"
        assert not incoming.exists()

    @pytest.mark.parametrize(
        "reason",
        ["live-helper", "unknown-helper", "fresh", "unmatched-installed", "unmatched-saved"],
    )
    def test_preserves_unresolved_state(self, transaction, monkeypatch, reason):
        install = transaction
        now = self.age(install)
        if reason == "live-helper":
            monkeypatch.setattr(self_update, "_windows_helper_is_alive", lambda pid: True)
        elif reason == "unknown-helper":
            record = self_update._windows_transaction(install)
            record["helper_pid"] = None
            self_update._write_windows_transaction(install, record)
        elif reason == "fresh":
            now = self_update._windows_transaction_path(install).stat().st_mtime
        elif reason == "unmatched-installed":
            install.write_bytes(b"unidentified")
        else:
            install.with_name(install.name + ".previous_old").write_bytes(b"unidentified")
        before = {p.name: p.read_bytes() for p in install.parent.iterdir()}
        self_update.recover_stranded_rollback(now=now)
        assert {p.name: p.read_bytes() for p in install.parent.iterdir()} == before

    def test_unmatched_backup_does_not_inherit_stale_label(self, transaction):
        self_update._previous_path(transaction).write_bytes(b"unidentified")
        assert self_update.rollback_available() == ""

    def test_unresolved_transaction_refuses_new_rollback_before_staging(
        self, transaction, monkeypatch
    ):
        monkeypatch.setattr(self_update.sys, "platform", "win32")
        monkeypatch.setattr(self_update, "_sidecar_dir", lambda: transaction.parent / "config")
        assert self_update.rollback("replacement-version", restart=False) is False
        assert self_update._previous_path(transaction).read_bytes() == b"original"
        assert not transaction.with_name(transaction.name + ".rollback").exists()
