"""Tiny local HTTP settings server for the Runway Sidecar tray app.

Binds to 127.0.0.1 on port 17653 (tries up to 17672 if busy).
Serves a self-contained dark-themed settings form; saves changes to
config.json and hot-reloads the daemon without a restart.

Every request but /pair-request needs the session cookie (see settings_auth).
"""

import json
import logging
import os
import pathlib
import secrets
import socket
import socketserver
import subprocess
import sys
import threading
import webbrowser
from collections import deque
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qs, parse_qsl, urlencode, urlparse

from sidecar_app.settings_auth import LAUNCH_PARAM, SettingsAuth, matches, peer_is_own_user
from sidecar_app.settings_page import _CSS, _HTML, _PAIR_HTML

logger = logging.getLogger(__name__)

_DEFAULT_PORT = 17653
#: Seconds a client may stall on a connection before its handler gives up.
CLIENT_TIMEOUT = 30
_FULL_DISK_ACCESS_URL = "x-apple.systempreferences:com.apple.preference.security?Privacy_AllFiles"


def _open_full_disk_access() -> None:
    """Open macOS System Settings -> Privacy & Security -> Full Disk Access."""
    if sys.platform == "darwin":
        subprocess.Popen(["/usr/bin/open", _FULL_DISK_ACCESS_URL])


_LOCKED_HTML = (
    '<!DOCTYPE html><meta charset="utf-8"><title>Runway Sidecar</title>'
    "<p>Open this page from the Runway Sidecar tray icon.</p>"
)


# ---------------------------------------------------------------------------
# HTTP handler
# ---------------------------------------------------------------------------


class _Handler(BaseHTTPRequestHandler):
    server: "_SettingsServer"  # type annotation for IDE
    # Applied by ``StreamRequestHandler.setup``: an idle or stalled client
    # cannot pin its handler thread.
    timeout = CLIENT_TIMEOUT

    def log_message(self, fmt: str, *args: object) -> None:  # noqa: A002
        pass  # suppress access log noise

    def _valid_host(self) -> bool:
        expected = f"127.0.0.1:{self.server.server_address[1]}"
        if self.headers.get("Host", "") != expected:
            self.send_error(403, "Forbidden")
            return False
        return True

    def _has_session(self) -> bool:
        return self.server.auth.has_session(
            self.headers.get("Cookie", ""), self.server.server_address[1]
        )

    def _start_session(self, path: str, query: list[tuple[str, str]]) -> None:
        """Swap the launch token in the URL for the session cookie."""
        given = next(value for key, value in query if key == LAUNCH_PARAM)
        if not matches(given, self.server.auth.launch_token) or not peer_is_own_user(
            self.client_address[:2], self.server.server_address[:2]
        ):
            self.send_error(403, "Forbidden")
            return
        rest = urlencode([(k, v) for k, v in query if k != LAUNCH_PARAM])
        self.send_response(303)
        # *path* is one of the two literals do_GET allows, never request text.
        self.send_header("Location", f"{path}?{rest}" if rest else path)
        self.send_header(
            "Set-Cookie", self.server.auth.session_cookie(self.server.server_address[1])
        )
        self.send_header("Content-Length", "0")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

    def do_GET(self) -> None:
        if not self._valid_host():
            return
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qsl(parsed.query, keep_blank_values=True)
        if path in ("/", "/pair") and any(key == LAUNCH_PARAM for key, _ in query):
            self._start_session("/" if path == "/" else "/pair", query)
            return
        if not self._has_session():
            if path == "/":
                self._send_html(_LOCKED_HTML, 403)
            else:
                self.send_error(403, "Forbidden")
            return
        if path == "/":
            self._serve_settings_page()
        elif path == "/pair":
            self._serve_pair_page()
        elif path == "/sources":
            from scripts.sidecar_pkg import source_protocol
            from scripts.sidecar_pkg.local_paths import get_sidecar_dir
            from scripts.sidecar_pkg.source_settings import report

            config = self.server.get_config()
            try:
                sources = source_protocol.synced_report(
                    config, get_sidecar_dir() / "source-control.json", report
                )
            except Exception:
                logger.exception("Source report failed")
                self._send_json({"ok": False, "error": "Could not build the source report"}, 500)
                return
            self._send_json(sources)
        elif path == "/status":
            self._serve_status()
        elif path == "/logs":
            self._serve_logs()
        else:
            self.send_error(404)

    def do_POST(self) -> None:
        if not self._valid_host():
            return
        # Hand-off from a second sidecar process that was launched with a
        # runway-sidecar:// URL (Windows protocol handler). Authenticated by the
        # per-run token in the owner-only control file, not by Origin — it is
        # not a browser request. A browser can't forge it: the custom header
        # forces a CORS preflight we never answer, and it can't read the token.
        if urlparse(self.path).path == "/pair-request":
            self._handle_pair_request()
            return
        # CSRF guard: modern browsers send Origin on EVERY POST (same- or
        # cross-origin) since ~2020. We require it to be present AND match
        # our bound address — falling back to "missing = trusted" was the
        # historical loophole some non-browser clients exploited.
        origin = self.headers.get("Origin", "")
        allowed = f"http://127.0.0.1:{self.server.server_address[1]}"
        if origin != allowed or not self._has_session():
            self.send_error(403, "Forbidden")
            return

        path = urlparse(self.path).path
        if path == "/sources":
            self._handle_sources()
        elif path == "/save":
            self._handle_save()
        elif path == "/pair":
            self._handle_pair()
        elif path.startswith("/action/"):
            self._handle_action(path[len("/action/") :])
        else:
            self.send_error(404)

    # ------------------------------------------------------------------
    # Handlers
    # ------------------------------------------------------------------

    def _serve_settings_page(self) -> None:
        config = self.server.config_snapshot()
        status = self.server.get_status()
        html = _HTML.substitute(
            css=_CSS,
            api_url=_esc(config.get("api_url", "")),
            version=_esc(status.get("version", "?")),
            sidecar_id=_esc(status.get("sidecar_id", "")),
        )
        self._send_html(html)

    def _serve_status(self) -> None:
        self._send_json(self.server.get_status())

    def _serve_logs(self) -> None:
        from sidecar_app.config import get_log_path

        try:
            log_path = get_log_path()
            with open(log_path, encoding="utf-8", errors="replace") as f:
                lines = deque(f, maxlen=200)
            self._send_json({"lines": [line.rstrip() for line in lines]})
        except Exception as exc:
            self._send_json({"lines": [], "error": str(exc)})

    def _handle_sources(self) -> None:
        from scripts.sidecar_pkg.source_settings import update

        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 16384:
                raise ValueError("Invalid source request size")
            command = json.loads(self.rfile.read(length))
            if isinstance(command, dict) and command.get("action") == "authorize":
                from scripts.sidecar_pkg.source_catalog import catalog
                from scripts.sidecar_pkg.source_setup import SETUP

                source_id = command.get("source_id")
                if not isinstance(source_id, str) or source_id not in catalog():
                    raise ValueError("Unknown scraper")
                state = SETUP.start(source_id)
                self._send_json(
                    {"ok": state != "Off", "state": state}, 200 if state != "Off" else 409
                )
                return
            if isinstance(command, dict) and command.get("action") == "authorize_all":
                import sys

                from scripts.sidecar_pkg.source_catalog import catalog
                from scripts.sidecar_pkg.source_settings import browsers
                from scripts.sidecar_pkg.source_setup import SETUP

                # Every source that is on here and belongs to this platform; the controller
                # skips what is already authorized and groups what shares a Keychain item.
                selected = browsers(self.server.config_snapshot())
                ids = [
                    i
                    for i, d in catalog().items()
                    if sys.platform in d.platforms
                    and (d.browser_key is None or selected[d.browser_key])
                ]
                self._send_json({"ok": True, "run": SETUP.start_all(ids)})
                return
            if isinstance(command, dict) and command.get("action") == "authorize_cancel":
                from scripts.sidecar_pkg.source_setup import SETUP

                SETUP.cancel()
                self._send_json({"ok": True, "run": SETUP.run_report()})
                return
            with self.server.config_lock:
                updated = update(self.server.get_config(), command)
                self.server.save_config(updated)
        except (ValueError, TypeError):
            self._send_json({"ok": False, "error": "Invalid source action"}, 400)
            return
        except OSError:
            self._send_json({"ok": False, "error": "Could not save local source permissions"}, 500)
            return
        self._send_json({"ok": True})

    def _handle_save(self) -> None:
        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length).decode("utf-8", errors="replace")
        params = parse_qs(raw, keep_blank_values=True)

        def first(key: str, default: str = "") -> str:
            vals = params.get(key, [default])
            return vals[0].strip() if vals else default

        api_url = first("api_url")
        api_key = first("api_key")

        if not api_url:
            self._send_json({"ok": False, "error": "API URL is required"}, 400)
            return

        from scripts.sidecar_pkg.transport import ServerURLError, validate_server_url

        try:
            api_url = validate_server_url(api_url, base=True)
        except ServerURLError as exc:
            self._send_json({"ok": False, "error": str(exc)}, 400)
            return

        try:
            with self.server.config_lock:
                new_config = dict(self.server.get_config())
                new_config["api_url"] = api_url
                if api_key:
                    new_config["api_key"] = api_key
                self.server.save_config(new_config)
            self._send_json({"ok": True})
        except Exception as exc:
            logger.error(f"Settings save error: {exc}")
            self._send_json({"ok": False, "error": str(exc)}, 500)

    def _serve_pair_page(self) -> None:
        from scripts.sidecar_pkg import pairing

        query = parse_qs(urlparse(self.path).query)
        server = (query.get("server") or [""])[0]
        code = (query.get("code") or [""])[0]
        from_link = bool(server and code)
        try:
            shown = pairing.normalize_server(server) if server else ""
        except pairing.PairingError:
            shown = server
        config = self.server.config_snapshot()
        current = str(config.get("api_url") or "")
        has_key = bool(config.get("api_key")) and config.get("api_key") != "REPLACE_ME"
        replace_note = ""
        if has_key and current and shown and current.rstrip("/") != shown:
            replace_note = (
                '<div class="warn">This replaces the server this sidecar currently reports to: '
                f"<strong>{_esc(current)}</strong></div>"
            )
        status = self.server.get_status()
        self._send_html(
            _PAIR_HTML.substitute(
                css=_CSS,
                server=_esc(server),
                code=_esc(code),
                server_display=_esc(shown or "—"),
                readonly="readonly" if from_link else "",
                replace_note=replace_note,
                version=_esc(status.get("version", "?")),
            )
        )

    def _handle_pair(self) -> None:
        from scripts.sidecar_pkg import pairing

        length = int(self.headers.get("Content-Length", 0))
        params = parse_qs(self.rfile.read(length).decode("utf-8", errors="replace"))
        try:
            target = pairing.PairTarget(
                server=pairing.normalize_server((params.get("server") or [""])[0]),
                code=pairing.normalize_code((params.get("code") or [""])[0]),
            )
            hostname = self.server.get_status().get("sidecar_id") or None
            # config carries ca_bundle / tls_insecure, as in the CLI's --pair.
            creds = pairing.redeem(target, hostname=hostname, config=self.server.config_snapshot())
        except pairing.PairingError as exc:
            self._send_json({"ok": False, "error": str(exc)}, 400)
            return
        try:
            with self.server.config_lock:
                new_config = dict(self.server.get_config())
                for field in ("device_id", "device_key", "device_api_url"):
                    new_config.pop(field, None)
                new_config.update(creds)
                self.server.save_config(new_config)
        except Exception as exc:
            logger.error(f"Pairing save error: {exc}")
            self._send_json({"ok": False, "error": f"Paired, but saving failed: {exc}"}, 500)
            return
        logger.info(f"Paired with {creds['api_url']}")
        self._send_json({"ok": True, "api_url": creds["api_url"]})

    def _handle_pair_request(self) -> None:
        token = self.headers.get("X-Runway-Control", "")
        if not matches(token, self.server.control_token):
            self.send_error(403, "Forbidden")
            return
        try:
            length = int(self.headers.get("Content-Length", 0))
        except ValueError:
            length = -1
        # A hand-off body is one small JSON object. Refuse anything else
        # outright rather than reading part of it and leaving the rest unread.
        if not 0 <= length <= 8192:
            self.send_error(413 if length > 8192 else 400)
            return
        try:
            url = str(json.loads(self.rfile.read(length) or b"{}").get("url", ""))
        except ValueError:
            url = ""
        if self.server.on_pair_url is None or not url:
            self.send_error(400)
            return
        self.server.on_pair_url(url)
        self._send_json({"ok": True})

    def _handle_action(self, action: str) -> None:
        try:
            if action == "dashboard":
                self.server.open_dashboard()
            elif action == "logs":
                self.server.open_logs()
            elif action == "config":
                self.server.open_config()
            elif action == "full_disk_access":
                self.server.open_full_disk_access()
            self._send_json({"ok": True})
        except Exception as exc:
            self._send_json({"ok": False, "error": str(exc)}, 500)

    # ------------------------------------------------------------------
    # Response helpers
    # ------------------------------------------------------------------

    def _send_html(self, html: str, code: int = 200) -> None:
        body = html.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, data: dict, code: int = 200) -> None:
        body = json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)


def _esc(s: str) -> str:
    """HTML-escape a string for safe embedding in attribute values."""
    return (
        str(s)
        .replace("&", "&amp;")
        .replace('"', "&quot;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


# ---------------------------------------------------------------------------
# Custom TCPServer that carries shared state
# ---------------------------------------------------------------------------


class _SettingsServer(socketserver.ThreadingTCPServer):
    # One thread per request, so an idle connection blocks neither the other
    # requests nor ``shutdown()`` (and with it Quit).
    daemon_threads = True
    # SO_REUSEADDR permits multiple listeners on the same port on Windows.
    # os.name describes the running process at import, including PyInstaller builds.
    allow_reuse_address = os.name != "nt"

    def server_bind(self) -> None:
        if os.name == "nt":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def __init__(
        self,
        host: str,
        port: int,
        get_config: Callable[[], dict],
        get_status: Callable[[], dict],
        save_config: Callable[[dict], None],
        open_dashboard: Callable[[], None],
        open_logs: Callable[[], None],
        open_config: Callable[[], None],
        open_full_disk_access: Callable[[], None] | None = None,
    ) -> None:
        super().__init__((host, port), _Handler)
        self.control_token = ""
        self.auth = SettingsAuth()
        # Held over each read-modify-write of the config by a request handler.
        self.config_lock = threading.Lock()
        self.on_pair_url: Callable[[str], None] | None = None
        self.get_config = get_config
        self.get_status = get_status
        self.save_config = save_config
        self.open_dashboard = open_dashboard
        self.open_logs = open_logs
        self.open_config = open_config
        self.open_full_disk_access = open_full_disk_access or _open_full_disk_access

    def config_snapshot(self) -> dict:
        """Copy the config for a reader, never halfway through a handler's save.

        ``save_config`` updates the live dict in place (clear, then update).
        """
        with self.config_lock:
            return dict(self.get_config())


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


class SettingsServer:
    """Manages the lifecycle of the local settings HTTP server."""

    def __init__(
        self,
        get_config: Callable[[], dict],
        get_status: Callable[[], dict],
        save_config: Callable[[dict], None],
        open_dashboard: Callable[[], None],
        open_logs: Callable[[], None],
        open_config: Callable[[], None],
        port: int = _DEFAULT_PORT,
        open_full_disk_access: Callable[[], None] | None = None,
    ) -> None:
        self._get_config = get_config
        self._get_status = get_status
        self._save_config = save_config
        self._open_dashboard = open_dashboard
        self._open_logs = open_logs
        self._open_config = open_config
        self._open_full_disk_access = open_full_disk_access or _open_full_disk_access
        self._port = port
        self._server: _SettingsServer | None = None
        self._thread: threading.Thread | None = None
        # Authenticates /pair-request hand-offs from a second process; shared
        # with it through the owner-only control file (see write_control_file).
        self.control_token = secrets.token_urlsafe(32)
        self.auth = SettingsAuth()
        # Called with a user-facing message when a pairing link is unusable.
        self.notify: Callable[[str], None] = lambda msg: logger.warning(msg)

    def start(self) -> int:
        """Start the server. Returns the actual port it bound to."""
        port = self._port
        for _ in range(20):
            try:
                self._server = _SettingsServer(
                    "127.0.0.1",
                    port,
                    self._get_config,
                    self._get_status,
                    self._save_config,
                    self._open_dashboard,
                    self._open_logs,
                    self._open_config,
                    self._open_full_disk_access,
                )
                break
            except OSError:
                port += 1
        else:
            raise RuntimeError("Settings server: could not bind to any port in range")

        self._port = self._server.server_address[1]  # the bound port (port=0 → OS-assigned)
        self._server.control_token = self.control_token
        self._server.auth = self.auth
        self._server.on_pair_url = self.open_pair
        self._thread = threading.Thread(
            target=self._server.serve_forever,
            name="SettingsServer",
            daemon=True,
        )
        self._thread.start()
        logger.info(f"Settings server at http://127.0.0.1:{self._port}")
        return self._port

    @property
    def port(self) -> int:
        return self._port

    def _url(self, path: str, **query: str) -> str:
        query[LAUNCH_PARAM] = self.auth.launch_token
        return f"http://127.0.0.1:{self._port}{path}?{urlencode(query)}"

    def open(self) -> None:
        """Open the settings page in the default browser."""
        webbrowser.open(self._url("/"))

    def open_pair(self, url: str | None = None) -> None:
        """Show the pairing confirmation page for a runway-sidecar:// *url*.

        Never pairs by itself: it only opens the page on which the user
        confirms (or cancels) after seeing the target server. With no *url*
        it opens the manual "pair with a code" form.
        """
        from scripts.sidecar_pkg import pairing

        query: dict[str, str] = {}
        if url:
            try:
                target = pairing.parse_pair_url(url)
            except pairing.PairingError as exc:
                self.notify(f"Couldn't use that pairing link: {exc}")
                return
            query = {"server": target.server, "code": target.code}
        webbrowser.open(self._url("/pair", **query))

    def write_control_file(self, path: pathlib.Path) -> None:
        """Publish ``{port, token, pid}`` so a second process can hand off a link.

        Owner-only (0600), written atomically; removed by ``stop()``.
        """
        payload = json.dumps({"port": self._port, "token": self.control_token, "pid": os.getpid()})
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(payload)
        os.replace(tmp, path)
        self._control_file = path

    def stop(self) -> None:
        """Shut down the server gracefully."""
        control = getattr(self, "_control_file", None)
        if control is not None:
            try:
                control.unlink()
            except OSError:
                # Already removed; a stale file is harmless (its token dies
                # with this process and the port is re-probed on connect).
                pass
        if self._server:
            self._server.shutdown()
            self._server = None
