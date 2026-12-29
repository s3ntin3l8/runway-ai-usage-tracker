"""Bootstrap entry point for the Runway sidecar desktop app."""

import atexit
import logging
import socket
import sys
import threading
import webbrowser

from scripts.sidecar_pkg import exit_diagnostics
from scripts.sidecar_pkg.minimax_code_probe import probe_command
from scripts.sidecar_pkg.signatures import verification_command

# Run before desktop imports/initialization so this diagnostic works headlessly.
verification_command(sys.argv[1:])
probe_command(sys.argv[1:])
if sys.argv[1:2] == ["--authorize-keychain-source"]:
    from scripts.sidecar_pkg.source_setup import authorization_command

    authorization_command(sys.argv[1:])

if sys.argv[1:2] == ["--authorize-claude-keychain"]:
    from scripts.sidecar_pkg.keychain_authorization import authorization_command

    authorization_command(sys.argv[1:])

if sys.argv[1:] == ["--register-login-item"]:
    # Run by the Windows installer, so both login mechanisms come from one place.
    from sidecar_app.autostart import install_login_item

    install_login_item()
    raise SystemExit(0)

if sys.argv[1:] == ["--runway-keychain-worker"]:
    from scripts.sidecar_pkg.keychain_worker import worker_main

    worker_main()
    raise SystemExit(0)

from sidecar_app import __version__
from sidecar_app.autostart import ensure_relaunch_task
from sidecar_app.config import (
    get_config_path,
    get_log_path,
    load_config,
    setup_logging,
    watch_config,
    write_template_config,
)
from sidecar_app.daemon import TrayDaemon
from sidecar_app.relaunch import (
    acquire_lock_quietly,
    clear_quit,
    relaunch_suppressed,
)
from sidecar_app.settings_server import SettingsServer
from sidecar_app.tray import MOVE_TO_APPLICATIONS_MSG, SidecarTray, _notify, _open_in_editor
from sidecar_app.updater import UpdateChecker
from sidecar_app.url_events import (
    CONTROL_FILE,
    forward_to_running,
    install_macos_url_handler,
    pair_url_from_argv,
)
from sidecar_app.win_task import RELAUNCH_ARG

_FALLBACK_CONFIG: dict = {
    "api_url": "http://localhost:8765",
    "api_key": "",
}


def _apply_login_dirs(config: dict) -> None:
    """Pick up claude_config_dirs / codex_home like the CLI daemon does; never fatal."""
    try:
        from sidecar_app.daemon import _sidecar

        _sidecar.configure_login_dirs(config)
    except Exception:
        logging.warning("Could not apply login-dir config", exc_info=True)


def _apply_auto_update_local(config: dict) -> None:
    """Mirror config.json's `auto_update` onto scripts.sidecar like the CLI daemon does,
    so the heartbeat reports the effective value, not the server's. Never fatal."""
    try:
        from sidecar_app.daemon import _sidecar

        local = config.get("auto_update")
        _sidecar._AUTO_UPDATE_LOCAL = None if local is None else bool(local)
    except Exception:
        logging.warning("Could not apply auto_update config", exc_info=True)


def _apply_config_overrides(config: dict) -> None:
    """Config-driven sidecar settings applied at startup and on every reload, so the
    two paths cannot drift apart."""
    _apply_login_dirs(config)
    _apply_auto_update_local(config)


def main() -> None:  # noqa: PLR0915 — known-debt: tray-app bootstrap entrypoint, splits poorly
    from app.core.console import force_utf8_console
    from scripts.sidecar_pkg.runtime_cleanup import release_retired_runtime
    from scripts.sidecar_pkg.self_update import reclaim_stale_state, register_pre_exec_hook

    # Before setup_logging(): a redirected stdout/stderr uses the locale code
    # page on Windows, which cannot encode the glyphs and emoji some log lines
    # carry.
    force_utf8_console()

    # A launch by the Windows relaunch task stays silent unless it takes over:
    # no log lines while the sidecar is running, was quit or is being updated.
    relaunched = RELAUNCH_ARG in sys.argv[1:]
    if relaunched:
        if relaunch_suppressed():
            return
    else:
        clear_quit()

    release_retired_runtime()
    # 0. Enable logging to file (a relaunch first has to win the lock below)
    if not relaunched:
        setup_logging(log_level="INFO", file_enabled=True)

    # 0b. Single-instance guard. Reuses the CLI daemon's battle-tested pid-file
    # lock (O_EXCL create + stale-pid cleanup) so a login-launched copy, a manual
    # double launch, or a tray-vs-CLI overlap can't run two collection loops on
    # one host. DaemonRunner never touches this file, so acquiring it here is safe.
    from sidecar_app.daemon import _sidecar  # same module instance the daemon uses

    _sidecar.ensure_dirs()  # get_sidecar_dir() must exist before the O_EXCL open
    # Before the lock: taking over a stale one reports the previous run's last log line.
    exit_diagnostics.install(get_log_path())
    control_path = _sidecar.get_sidecar_dir() / CONTROL_FILE
    # A runway-sidecar:// link that launched us (Windows protocol handler).
    pending_pair_url = pair_url_from_argv(sys.argv)
    if relaunched:
        if not acquire_lock_quietly(
            _sidecar.write_pid_file,
            lambda: setup_logging(log_level="INFO", file_enabled=True),
        ):
            return
        logging.info("Started by the relaunch task; the previous sidecar process was gone.")
    elif not _sidecar.write_pid_file():
        if pending_pair_url and forward_to_running(control_path, pending_pair_url):
            exit_diagnostics.log_exit("handed the pairing link to the running sidecar")
            return
        exit_diagnostics.log_exit(
            "another Runway sidecar is already running", level=logging.WARNING
        )
        return
    atexit.register(_sidecar.remove_pid_file)
    exit_diagnostics.watch_termination_signals(_sidecar.remove_pid_file)
    # A Windows self-update ends in os._exit, which skips atexit, so the lock has
    # to be released through the pre-exec hook as well — otherwise the relaunched
    # sidecar reads the outgoing (dead) PID from the lock file, reports "already
    # running" and exits.
    register_pre_exec_hook(_sidecar.remove_pid_file, on_failure=_sidecar.write_pid_file)
    reclaim_stale_state()
    # Not after a relaunch: the task exists, and this process is its running instance.
    if not relaunched:
        ensure_relaunch_task()

    # 1. Find config path
    config_path = get_config_path()

    # 2. Load config (handle missing without calling sys.exit)
    needs_setup_notification = False
    if not config_path.exists():
        write_template_config(config_path)
        config = dict(_FALLBACK_CONFIG)
        needs_setup_notification = True
    else:
        try:
            config = load_config(str(config_path))
        except SystemExit:
            # load_config calls sys.exit on validation errors; treat as broken config
            config = dict(_FALLBACK_CONFIG)
        except Exception:
            config = dict(_FALLBACK_CONFIG)

    _apply_config_overrides(config)

    # 3. Inject runtime metadata into config before handing to daemon
    config["sidecar_version"] = __version__

    # 4. Create daemon + tray
    daemon = TrayDaemon(config)
    tray = SidecarTray(daemon, config, config_path)

    # 5. Wire status change callback
    daemon.on_status_change = tray._update_icon

    # 6. Wire update checker
    def _auto_update_decision() -> tuple[bool, str]:
        """(enabled, source): explicit `auto_update` config beats the server's value
        (synced onto scripts.sidecar by the daemon ingest loop)."""
        import scripts.sidecar as _sidecar

        # config is read on each call so a hot reload applies.
        return _sidecar.auto_update_decision(config.get("auto_update"))

    def on_update_available(current: str, latest: str) -> None:
        tray.set_update_available(True)
        # Self-install in the background when auto-update is effectively on. The
        # checker already runs on a daemon thread, so a direct call is fine; the
        # apply layer no-ops on non-frozen / Docker runs.
        if _auto_update_decision()[0]:
            try:
                from scripts.sidecar_pkg.self_update import self_update
                from sidecar_app.updater import _resolve_channel

                self_update(__version__, _resolve_channel())
            except Exception:
                logging.warning("Background self-update failed", exc_info=True)

    def _logged_auto_update_decision() -> tuple[bool, str] | None:
        import scripts.sidecar as _sidecar

        return _sidecar.logged_auto_update_decision(config.get("auto_update"))

    checker = UpdateChecker(
        on_update_available=on_update_available,
        auto_update_getter=_logged_auto_update_decision,
    )
    try:
        import scripts.sidecar as _sidecar_mod

        # The first check runs before any check-in has delivered the fleet's
        # auto-update flag; re-check when the daemon learns it. Bound before the
        # thread starts so an early check-in can never find it unset.
        _sidecar_mod._UPDATE_RECHECK = checker.poke
    except Exception:
        logging.debug("Update re-check hook not installed", exc_info=True)
    checker.start()

    # 7. Wire config hot-reload (file watcher + manual "Reload Config" menu item)
    _watcher_stop = threading.Event()

    def _on_config_change(new_config: dict) -> None:
        new_config["sidecar_version"] = __version__
        old_key = config.get("api_key", "")
        new_key = new_config.get("api_key", "")
        old_url = config.get("api_url", "")
        new_url = new_config.get("api_url", "")

        config.clear()
        config.update(new_config)
        _apply_config_overrides(new_config)

        credentials_changed = (new_key != old_key) or (new_url != old_url)
        if credentials_changed:
            logging.info("Config reloaded: credentials changed — restarting daemon")
            daemon.stop()
            daemon.configure(new_config)
            if new_key and new_key != "REPLACE_ME":
                daemon.start()
        else:
            daemon.configure(new_config)
            logging.info("Config reloaded (no credentials change)")

    def _manual_reload() -> None:
        """Called when the user clicks 'Reload Config' in the tray menu."""
        try:
            new_config = load_config(str(config_path))
            _on_config_change(new_config)
        except (Exception, SystemExit) as e:
            logging.warning(f"Manual config reload failed: {e}")

    tray._on_reload_config = _manual_reload
    watch_config(config_path, _on_config_change, _watcher_stop)

    # 8. Start settings server (opens in browser from tray menu)
    def _settings_get_status() -> dict:
        from scripts.sidecar_pkg.identity import normalize_sidecar_id

        return {
            "status": daemon.status,
            "stats": daemon.stats_summary,
            "version": __version__,
            # Normalized to match the id reported to the server on ingest.
            "sidecar_id": normalize_sidecar_id(socket.gethostname()),
        }

    def _settings_save_config(new_config: dict) -> None:
        from sidecar_app.config import save_local_config

        save_local_config(
            config_path, {k: v for k, v in new_config.items() if not k.startswith("sidecar_")}
        )
        _on_config_change(new_config)

    def _open_dashboard() -> None:
        webbrowser.open(config.get("api_url", "http://localhost:8765"))

    def _open_logs() -> None:
        _open_in_editor(get_log_path())

    def _open_config_file() -> None:
        _open_in_editor(config_path)

    settings_server = SettingsServer(
        get_config=lambda: config,
        get_status=_settings_get_status,
        save_config=_settings_save_config,
        open_dashboard=_open_dashboard,
        open_logs=_open_logs,
        open_config=_open_config_file,
    )
    settings_server.start()
    tray._settings_server = settings_server
    settings_server.notify = lambda msg: _notify(tray._icon, msg)
    try:
        settings_server.write_control_file(control_path)
    except OSError:
        logging.warning(
            "Could not write %s; pairing links from a second launch won't work", control_path
        )
    # macOS delivers runway-sidecar:// links as Apple Events to this process;
    # the handler must be registered before the tray's run loop starts.
    install_macos_url_handler(settings_server.open_pair)

    # 9. Start daemon only when credentials are present
    api_key = config.get("api_key", "")
    if api_key and api_key != "REPLACE_ME":
        daemon.start()

    # 10. Run tray — blocks main thread
    from scripts.sidecar_pkg.self_update import running_from_disk_image

    from_disk_image = running_from_disk_image()
    if from_disk_image:
        logging.warning(
            "Running from the disk image (%s); updates and login item disabled", sys.executable
        )

    def notify_on_start() -> None:
        if pending_pair_url:
            settings_server.open_pair(pending_pair_url)
        if from_disk_image:
            _notify(tray._icon, MOVE_TO_APPLICATIONS_MSG, "Runway Sidecar — Move to Applications")
        elif needs_setup_notification:
            _notify(
                tray._icon,
                "Edit config.json to connect to your Runway server, then restart.",
                "Runway Sidecar — Setup Required",
            )
        else:
            tray.notify_reauthorization()

    try:
        tray.run(after_start=notify_on_start)
        # A no-op after Quit or self-update, which already logged their reason.
        exit_diagnostics.log_exit("tray loop ended")
    finally:
        # Stop credential work before tearing down the tray's supporting threads.
        daemon.stop()
        checker.stop()
        _watcher_stop.set()
        settings_server.stop()


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        exit_diagnostics.log_fatal(exc)
