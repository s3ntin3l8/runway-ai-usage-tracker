"""pystray-based system tray icon for the Runway sidecar."""

import logging
import math
import pathlib
import queue
import subprocess
import sys
import threading
import time
import webbrowser
from collections.abc import Callable

import pystray
from PIL import Image, ImageDraw

if sys.platform == "darwin":
    from PyObjCTools.AppHelper import callAfter as _call_after  # noqa: N813 — PyObjC API

from scripts.sidecar_pkg import exit_diagnostics
from sidecar_app.autostart import (
    ensure_relaunch_task,
    install_login_item,
    is_login_item_installed,
    remove_login_item,
    remove_relaunch_task,
)
from sidecar_app.daemon import TrayDaemon
from sidecar_app.relaunch import mark_quit

RELEASES_URL = "https://github.com/s3ntin3l8/runway-ai-usage-tracker/releases"
_MANUAL_CHECK_COOLDOWN_SECONDS = 60
# Windows' tooltip buffer holds 128 UTF-16 code units including the terminator.
_WINDOWS_TITLE_MAX_UNITS = 127
logger = logging.getLogger(__name__)

# Logo used as the base tray icon — rendered from assets/logo.svg by `make logo`
# (sidecar_app/assets/generate_app_icons.py); bundled via the specs' assets dir.
if getattr(sys, "frozen", False):
    _LOGO_PATH = pathlib.Path(sys._MEIPASS) / "assets" / "tray-logo.png"  # type: ignore[attr-defined]
else:
    _LOGO_PATH = pathlib.Path(__file__).parent / "assets" / "tray-logo.png"

_STATUS_TITLE: dict[str, str] = {
    "ok": "Runway Sidecar — Healthy",
    "warn": "Runway Sidecar — Warning",
    "err": "Runway Sidecar — Error",
    "paused": "Runway Sidecar — Paused",
    "starting": "Runway Sidecar — Starting",
}

# Status dot colours — bottom-right corner overlay on the logo
_STATUS_DOT_COLOR: dict[str, tuple[int, int, int]] = {
    "ok": (0x22, 0xC5, 0x5E),  # green
    "warn": (0xF5, 0x9E, 0x0B),  # amber
    "err": (0xEF, 0x44, 0x44),  # red
    "paused": (0x9C, 0xA3, 0xAF),  # grey
    "starting": (0xF5, 0x9E, 0x0B),  # amber
}


def _fit_windows_title(title: str) -> str:
    """Shorten *title* with an ellipsis to fit the Windows tooltip buffer."""
    encoded = title.encode("utf-16-le", "surrogatepass")
    if len(encoded) <= _WINDOWS_TITLE_MAX_UNITS * 2:
        return title
    # "ignore" drops the half of a surrogate pair that the cut may leave behind.
    kept = encoded[: (_WINDOWS_TITLE_MAX_UNITS - 1) * 2].decode("utf-16-le", "ignore")
    return f"{kept}…"


def _build_status_icon(status: str) -> Image.Image:
    """Return a 128×128 RGBA tray icon for *status*.

    macOS gets a monochrome template glyph; Windows/Linux get the full-colour
    mark (``tray-logo.png``) tight-cropped to fill the icon, plus a status dot.
    """
    if sys.platform == "darwin":
        return _build_status_icon_macos(status)
    return _build_status_icon_generic(status)


def _build_status_icon_macos(status: str) -> Image.Image:
    """macOS template icon: clean white pill shape with status dot (template rendering).

    macOS will render all non-transparent pixels as white/black regardless of color,
    so we build a minimalist shape: a centered vertical pill with a status dot.
    Size of the dot varies by status to convey rough state.

    pystray stretches the image to the full menu-bar height, so the glyph is inset
    in a centred ``CONTENT`` box (~72% of the canvas) to match native menu-bar icons.
    """
    SIZE = 128
    CONTENT = 92
    OFFSET = (SIZE - CONTENT) // 2
    SCALE = CONTENT / SIZE

    # Pill dimensions: narrow, centered vertical bar
    PILL_W = round(30 * SCALE)
    PILL_H = round(80 * SCALE)
    PILL_X = (SIZE - PILL_W) // 2
    PILL_Y = (SIZE - PILL_H) // 2

    # Status dot size varies per status to convey urgency/state
    # ok/starting: smaller (18); warn: medium (22); err: large (22); paused: small (14)
    DOT_SIZES = {
        "ok": 18,
        "warn": 22,
        "err": 22,
        "paused": 14,
        "starting": 18,
    }
    DOT = round(DOT_SIZES.get(status, 18) * SCALE)
    DOT_MARGIN = round(4 * SCALE)

    # Start with fully transparent canvas
    img = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Draw circle outline — matches the Runway logo's circular background
    RING = 4
    PAD = 3
    draw.ellipse(
        (OFFSET + PAD, OFFSET + PAD, OFFSET + CONTENT - PAD, OFFSET + CONTENT - PAD),
        outline=(255, 255, 255, 255),
        width=RING,
    )

    # Draw the main pill: rounded vertical rectangle, opaque white
    draw.rounded_rectangle(
        (PILL_X, PILL_Y, PILL_X + PILL_W, PILL_Y + PILL_H),
        radius=PILL_W // 2,
        fill=(255, 255, 255, 255),
    )

    # Draw status dot in the content box's bottom-right corner, opaque white
    x0 = OFFSET + CONTENT - DOT - DOT_MARGIN
    y0 = OFFSET + CONTENT - DOT - DOT_MARGIN
    draw.ellipse((x0, y0, x0 + DOT, y0 + DOT), fill=(255, 255, 255, 255))

    return img


def _build_status_icon_generic(status: str) -> Image.Image:
    """Windows/Linux: the full-colour Runway mark with a status dot."""
    SIZE = 128
    DOT = 24
    MARGIN = 2

    # tray-logo.png is the master mark on a transparent canvas; crop to the
    # disc so it fills the tray slot, then add a hair of padding.
    work = Image.open(_LOGO_PATH).convert("RGBA")
    bbox = work.getchannel("A").point(lambda a: 255 if a > 16 else 0).getbbox()
    if bbox:
        work = work.crop(bbox)
    w, h = work.size
    pad = max(int(w * 0.01), int(h * 0.01), 2)
    canvas = Image.new("RGBA", (w + 2 * pad, h + 2 * pad), (0, 0, 0, 0))
    canvas.paste(work, (pad, pad), work)

    # Scale to final target size
    img = canvas.resize((SIZE, SIZE), Image.LANCZOS)

    # Draw status dot in bottom-right corner
    r, g, b = _STATUS_DOT_COLOR.get(status, (0xF5, 0x9E, 0x0B))
    x0 = SIZE - DOT - MARGIN
    y0 = SIZE - DOT - MARGIN
    draw = ImageDraw.Draw(img)
    # White border for contrast on any background
    draw.ellipse((x0 - 2, y0 - 2, x0 + DOT + 2, y0 + DOT + 2), fill=(255, 255, 255, 255))
    draw.ellipse((x0, y0, x0 + DOT, y0 + DOT), fill=(r, g, b, 255))
    return img


MOVE_TO_APPLICATIONS_MSG = (
    "Runway Sidecar is running from the disk image. Drag it into Applications "
    "and open it from there to enable updates and Launch at Login."
)


def _notify(icon: "pystray.Icon | None", message: str, title: str = "Runway Sidecar") -> bool:
    """Best-effort tray notification (not every platform/backend supports it)."""
    if icon is None:
        return False
    try:
        icon.notify(message, title)
        return True
    except Exception:
        return False  # notifications not supported on all platforms


def _open_releases(_icon: pystray.Icon, _item: pystray.MenuItem) -> None:
    """Open the manual download page from the tray menu."""
    webbrowser.open(RELEASES_URL)


def _open_in_editor(path: pathlib.Path) -> None:
    """Open *path* in the system default editor."""
    if sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])  # noqa: S603 S607
    elif sys.platform == "win32":
        subprocess.Popen(["notepad.exe", str(path)])  # noqa: S603 S607
    else:
        subprocess.Popen(["xdg-open", str(path)])  # noqa: S603 S607


def _last_update_reason() -> str | None:
    """Why the last self-update did not install (e.g. lagging platform asset, full disk), if known."""
    try:
        from scripts.sidecar_pkg.self_update import last_skip_reason

        return last_skip_reason()
    except Exception:
        return None


def _roll_back(current_version: str) -> bool:
    """Roll back without the relaunch task in place.

    An older build would not honour a Quit; a build that does registers the task
    again when it starts.
    """
    from scripts.sidecar_pkg.self_update import rollback

    remove_relaunch_task()
    ok = False
    try:
        ok = rollback(current_version)
    finally:
        if not ok:
            ensure_relaunch_task()
    return ok


class SidecarTray:
    """pystray system tray icon + menu for the Runway sidecar."""

    def __init__(
        self,
        daemon: TrayDaemon,
        config: dict,
        config_path: pathlib.Path,
    ) -> None:
        self._daemon = daemon
        self._config = config
        self._config_path = config_path
        self._icon: pystray.Icon | None = None
        self._paused = False
        self._update_available = False
        self._manual_check_lock = threading.Lock()
        self._manual_check_started_at: float | None = None
        self._after_start: Callable[[], None] | None = None
        self._on_reload_config: Callable[[], None] | None = None
        self._settings_server: object | None = None  # SettingsServer, set by __main__
        # All application refreshes use this queue. The drain worker serializes
        # rendering; on macOS it posts each refresh to the AppKit main loop.
        self._update_queue: queue.Queue[str] = queue.Queue()
        # Version of the kept `.previous` build (None = no rollback offered).
        # Probed once here and after a failed rollback; an update relaunches
        # the process, which re-probes.
        self._rollback_version: str | None = None
        self._refresh_rollback()

    def _refresh_rollback(self) -> None:
        try:
            from scripts.sidecar_pkg.self_update import rollback_available

            self._rollback_version = rollback_available()
        except Exception:
            self._rollback_version = None

    # ------------------------------------------------------------------
    # Public
    # ------------------------------------------------------------------

    def set_update_available(self, flag: bool) -> None:
        """Set the update-available flag and refresh the tray title/menu."""
        self._update_available = flag
        self._update_icon(self._daemon.status)

    def notify_reauthorization(self) -> bool:
        """Notify once per code-identity change when Keychain sources need re-authorization."""
        if sys.platform != "darwin" or self._icon is None:
            return False
        from scripts.sidecar_pkg.source_consent import POLICY

        pending = POLICY.pending_reauthorization_notice()
        if not pending:
            return False
        message, identity = pending
        if not _notify(self._icon, message, "Runway Sidecar — Re-authorization Needed"):
            return False
        POLICY.acknowledge_reauthorization_notice(identity)
        return True

    def _check_updates_now(self, icon: pystray.Icon) -> None:
        """Report the selected channel's latest release without installing it."""
        try:
            from scripts.sidecar_pkg.update_check import check_once
            from sidecar_app import __version__
            from sidecar_app.updater import _resolve_channel

            available = check_once(__version__, _resolve_channel(), strict=True)
        except Exception:
            logger.warning("Manual update check failed", exc_info=True)
            _notify(
                icon,
                "Could not check for updates. Wait a minute before retrying, or view releases.",
            )
            return

        self.set_update_available(bool(available))
        if available:
            _notify(icon, f"Update available: {available}")
        else:
            _notify(icon, "Runway Sidecar is up to date.")

    def _start_update_check(self, icon: pystray.Icon) -> None:
        """Run at most one manual check per minute, with no overlapping requests."""
        if not self._manual_check_lock.acquire(blocking=False):
            _notify(icon, "An update check is already running.")
            return
        now = time.monotonic()
        if self._manual_check_started_at is not None:
            remaining = _MANUAL_CHECK_COOLDOWN_SECONDS - (now - self._manual_check_started_at)
            if remaining > 0:
                self._manual_check_lock.release()
                _notify(icon, f"Please wait {math.ceil(remaining)} seconds before checking again.")
                return
        self._manual_check_started_at = now

        def _run() -> None:
            try:
                self._check_updates_now(icon)
            finally:
                self._manual_check_lock.release()

        try:
            threading.Thread(target=_run, name="runway-manual-update-check", daemon=True).start()
        except Exception:
            self._manual_check_started_at = None
            self._manual_check_lock.release()
            logger.warning("Could not start manual update check", exc_info=True)
            _notify(icon, "Could not check for updates. Try again or view releases.")

    def run(self, after_start: Callable[[], None] | None = None) -> None:
        """Build the pystray icon and start the event loop (blocks)."""
        status = self._daemon.status
        title = self._build_title(status)
        img = _build_status_icon(status)

        self._after_start = after_start
        self._icon = pystray.Icon(
            name="runway-sidecar",
            icon=img,
            title=title,
            menu=self._build_menu(),
        )
        self._icon.run(setup=self._on_tray_ready)
        self._icon = None  # signal _drain_updates to exit

    def _on_tray_ready(self, icon: pystray.Icon) -> None:
        """Called by pystray once the icon is running; fires the after_start hook."""
        # pystray invokes setup on a worker. AppKit operations belong on the
        # main loop, including making the initial status item visible.
        if sys.platform == "darwin":
            _call_after(setattr, icon, "visible", True)
        else:
            icon.visible = True
        if self._after_start:
            self._after_start()
        threading.Thread(
            target=self._drain_updates, name="runway-tray-refresh", daemon=True
        ).start()

    def _drain_updates(self) -> None:
        """Serialize refreshes; dispatch AppKit work onto the main run loop.

        Windows' pystray backend supports worker-thread updates, so the drain
        worker renders there directly. It is not the native message-loop thread.
        pystray also refreshes its own menu on native menu activation.
        """
        while self._icon is not None:
            try:
                status = self._update_queue.get(timeout=1)
            except queue.Empty:
                continue
            try:
                if sys.platform == "darwin":
                    _call_after(self._apply_status_update, status)
                else:
                    self._apply_status_update(status)
            except Exception:
                logger.exception("Could not dispatch tray refresh")

    def _apply_status_update(self, status: str) -> None:
        """Render a queued refresh, ignoring callbacks delivered after shutdown."""
        icon = self._icon
        if icon is None:
            return
        try:
            image = _build_status_icon(status)
            if self._icon is not icon:
                return
            icon.icon = image
            icon.title = self._build_title(status)
            icon.update_menu()
        except Exception:
            logger.exception("Could not refresh tray")

    def _build_title(self, status: str) -> str:
        """Return the tray tooltip title with live stats and optional update notice."""
        base = _STATUS_TITLE.get(status, "Runway Sidecar")
        if self._update_available:
            base = f"{base} (update available)"
        stats = self._daemon.stats_summary
        title = f"{base}\n{stats}"
        return _fit_windows_title(title) if sys.platform == "win32" else title

    def _update_icon(self, status: str) -> None:
        """Enqueue an application refresh from a daemon, update worker, or menu."""
        if self._icon is None:
            return
        self._update_queue.put(status)

    # ------------------------------------------------------------------
    # Menu helpers
    # ------------------------------------------------------------------

    def _build_menu(self) -> pystray.Menu:
        """Construct the full context menu."""

        def title_text(item: pystray.MenuItem) -> str:
            return self._build_title(self._daemon.status)

        def pause_resume_text(item: pystray.MenuItem) -> str:
            return "Resume" if self._paused else "Pause"

        def on_open_settings(icon: pystray.Icon, item: pystray.MenuItem) -> None:
            if self._settings_server is not None:
                self._settings_server.open()  # type: ignore[attr-defined]

        def on_open_dashboard(icon: pystray.Icon, item: pystray.MenuItem) -> None:
            webbrowser.open(self._config.get("api_url", "http://localhost:8765"))

        def on_run_now(icon: pystray.Icon, item: pystray.MenuItem) -> None:
            self._daemon.trigger_now()

        def on_pause_resume(icon: pystray.Icon, item: pystray.MenuItem) -> None:
            if self._paused:
                self._daemon.resume()
                self._paused = False
            else:
                self._daemon.pause()
                self._paused = True
            self._update_icon(self._daemon.status)

        def on_reload_config(icon: pystray.Icon, item: pystray.MenuItem) -> None:
            if self._on_reload_config is not None:
                self._on_reload_config()

        def on_check_updates(icon: pystray.Icon, item: pystray.MenuItem) -> None:
            """Check the selected release channel without installing automatically."""
            self._start_update_check(icon)

        def on_install_update(icon: pystray.Icon, item: pystray.MenuItem) -> None:
            """Download, verify and install the available update on a worker thread."""

            def _run() -> None:
                from sidecar_app import __version__
                from sidecar_app.updater import _resolve_channel

                try:
                    from scripts.sidecar_pkg.self_update import self_update

                    ok = self_update(__version__, _resolve_channel())
                except Exception:
                    ok = False
                if not ok:
                    try:
                        icon.notify(
                            _last_update_reason()
                            or "Could not install the update automatically — "
                            "use View Releases… to download it.",
                            "Runway Sidecar",
                        )
                    except Exception:
                        pass  # notifications not supported on all platforms

            threading.Thread(target=_run, name="runway-self-update", daemon=True).start()

        def rollback_text(item: pystray.MenuItem) -> str:
            version = self._rollback_version
            return (
                f"Roll Back to v{version.lstrip('v')}"
                if version
                else "Roll Back to Previous Version"
            )

        def on_rollback(icon: pystray.Icon, item: pystray.MenuItem) -> None:
            """Swap the kept previous build back in and relaunch (worker thread)."""

            def _run() -> None:
                from sidecar_app import __version__

                try:
                    ok = _roll_back(__version__)
                except Exception:
                    ok = False
                if not ok:
                    _notify(icon, "Could not roll back — see the sidecar log for details.")
                    self._refresh_rollback()
                    self._update_icon(self._daemon.status)

            threading.Thread(target=_run, name="runway-rollback", daemon=True).start()

        def on_launch_at_login(icon: pystray.Icon, item: pystray.MenuItem) -> None:
            from scripts.sidecar_pkg.self_update import running_from_disk_image

            if is_login_item_installed():
                remove_login_item()
            elif running_from_disk_image():
                # The LaunchAgent would point into the mounted DMG, which is
                # gone after the next eject/reboot.
                _notify(icon, MOVE_TO_APPLICATIONS_MSG)
                return
            else:
                install_login_item()
            self._update_icon(self._daemon.status)

        def on_about(icon: pystray.Icon, item: pystray.MenuItem) -> None:
            from sidecar_app import __version__

            try:
                icon.notify(f"Version {__version__}", "Runway Sidecar")
            except Exception:
                pass  # notifications not supported on all platforms

        def on_quit(icon: pystray.Icon, item: pystray.MenuItem) -> None:
            mark_quit()
            exit_diagnostics.log_exit("tray Quit")
            icon.stop()
            self._daemon.stop()

        return pystray.Menu(
            pystray.MenuItem(title_text, None, enabled=False),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Settings…", on_open_settings),
            pystray.MenuItem("Open Dashboard", on_open_dashboard),
            pystray.MenuItem("Run Now", on_run_now),
            pystray.MenuItem(pause_resume_text, on_pause_resume),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(
                "Launch at Login",
                on_launch_at_login,
                checked=lambda item: is_login_item_installed(),  # noqa: ARG005
            ),
            pystray.MenuItem("Reload Config", on_reload_config),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Check for Updates…", on_check_updates),
            pystray.MenuItem("View Releases…", _open_releases),
            pystray.MenuItem(
                "Download & Install Update",
                on_install_update,
                visible=lambda item: self._update_available,  # noqa: ARG005
            ),
            pystray.MenuItem(
                rollback_text,
                on_rollback,
                visible=lambda item: self._rollback_version is not None,  # noqa: ARG005
            ),
            pystray.MenuItem("About", on_about),
            pystray.MenuItem("Quit", on_quit),
        )
