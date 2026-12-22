"""Sidecar configuration, log redaction and logging setup.

Split out of scripts/sidecar.py. Names tests patch on scripts.sidecar
(_open_directory, _hostname, _BASE_LOG_LEVEL / _LOG_LEVEL_SERVER) are read through
the sidecar facade at call time, so patches still reach the moved code.
This module must not import scripts.sidecar at import time (circular import).
"""

from __future__ import annotations

import json
import logging
import os
import platform
import re
import socket
import sys
import time
from collections import deque
from pathlib import Path
from typing import Any

from scripts.sidecar_pkg import local_paths
from scripts.sidecar_pkg import transport as server_http
from scripts.sidecar_pkg.offline_queue import _facade, _sidecar_attr

DEFAULT_CONFIG = {
    "heartbeat_seconds": 60,
    "providers": ["all"],
    "retry_attempts": 3,
    "retry_backoff_seconds": 5,
    "queue_max_size_mb": 10,
    "log_level": "INFO",
    "log_file_enabled": True,
    # NOTE: `auto_update` is intentionally NOT defaulted here. It is tri-state:
    # explicitly true/false in the user's config is a local override, while
    # absent (the default) defers to the server's fleet-wide `sidecar_auto_update`
    # flag. See _auto_update_enabled() and scripts/sidecar_pkg/self_update.py.
}

REQUIRED_CONFIG_FIELDS = ["api_url", "api_key"]


LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR")


def get_queue_dir() -> Path:
    """Get the queue directory for offline storage."""
    return _sidecar_attr("get_sidecar_dir")() / "queue"


def get_log_path() -> Path:
    """Get the log file path."""
    return _sidecar_attr("get_sidecar_dir")() / "sidecar.log"


_LOG_LINE_LIMIT = 4000
_LOG_SECRET_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?i)\b(Bearer|Basic)\s+[A-Za-z0-9._~+/=-]{8,}"), r"\1 [redacted]"),
    # key=value / "key": "value" for credential-looking names, incl. pydantic's
    # `input_value='...'`, which echoes the offending field's contents.
    (
        re.compile(
            r"(?i)(['\"]?\b[\w-]{0,40}(?:api[_-]?key|token|secret|password|passwd|cookie|"
            r"session|authorization|input_value)[\w-]{0,40}['\"]?\s*[:=]\s*)"
            r"(?!\d+\b)(?:\"[^\"]*\"|'[^']*'|[^\s,;}\]]+)"
        ),
        r"\1[redacted]",
    ),
    # CLI flags: --api-key abc, --token=abc
    (
        re.compile(r"(?i)(--[\w-]{0,20}(?:key|token|secret|password)[\w-]{0,20}[ =])\S+"),
        r"\1[redacted]",
    ),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]*"), "[redacted-jwt]"),
    (
        re.compile(r"\b(?:sk|gh[opusr]|github_pat|xai|pk)[-_][A-Za-z0-9_-]{16,}"),
        "[redacted-key]",
    ),
    # Anything else that looks like an opaque token (long, no separators).
    (re.compile(r"\b[A-Za-z0-9_-]{40,}\b"), "[redacted]"),
)


def redact_log_text(text: str) -> str:
    """Scrub credential-shaped content from a log line before it is stored or sent.

    Defence in depth: nothing should log a secret, but the sidecar forwards its
    log tail to the server and writes it to disk, so a stray one must not travel.
    """
    # Bounded input keeps the regexes cheap: this runs on every log record.
    if len(text) > _LOG_LINE_LIMIT:
        text = text[:_LOG_LINE_LIMIT] + "...[truncated]"
    for pattern, replacement in _LOG_SECRET_PATTERNS:
        text = pattern.sub(replacement, text)
    return text


class _RedactingFilter(logging.Filter):
    """Redacts a record's formatted message in place, for every handler it's on."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            record.msg = redact_log_text(record.getMessage())
            record.args = None
            if record.exc_info:
                # A traceback's message can carry a secret too (a validation error
                # echoing its input). Format it here, redact it, and clear exc_info
                # so the handler's formatter doesn't append the raw one.
                record.exc_text = redact_log_text(
                    logging.Formatter().formatException(record.exc_info)
                )
                record.exc_info = None
            elif record.exc_text:
                record.exc_text = redact_log_text(record.exc_text)
        except Exception:
            # Never let a formatting problem drop the record or leak its raw text.
            record.msg = "[log record could not be redacted]"
            record.args = None
            record.exc_info = None
            record.exc_text = None
        return True


def _tail_log(n: int = 20) -> list[str]:
    """Return the last *n* lines of the sidecar log file (best-effort, redacted).

    Lines are redacted again here because the file can hold lines written by an
    older sidecar version that did not redact at write time.
    """
    try:
        path = get_log_path()
        open_text = getattr(_facade(), "open", open)
        with open_text(path, encoding="utf-8", errors="replace") as f:
            lines = deque(f, maxlen=n)
        return [redact_log_text(line.rstrip()) for line in lines]
    except Exception:
        return []


def get_pid_file_path() -> Path:
    """Get the PID file path."""
    return _sidecar_attr("get_sidecar_dir")() / "sidecar.pid"


def get_hostname() -> str:
    """Get the cached, normalized sidecar id (call gethostname() once).

    Normalized to a stable id (lowercased first DNS label) so a host that flips
    between its FQDN and `.local`/short name doesn't register as duplicate
    sidecars. See scripts/sidecar_pkg/identity.py.
    """
    hostname = _sidecar_attr("_hostname")
    if hostname is None:
        from scripts.sidecar_pkg.identity import normalize_sidecar_id

        hostname = normalize_sidecar_id(socket.gethostname())
        _facade()._hostname = hostname
    return hostname


def ensure_dirs() -> None:
    """Ensure all required directories exist."""
    sidecar_dir = _sidecar_attr("get_sidecar_dir")()
    queue_dir = _sidecar_attr("get_queue_dir")()
    if os.name == "nt":
        sidecar_dir.mkdir(parents=True, exist_ok=True)
        queue_dir.mkdir(parents=True, exist_ok=True)
        return
    # The configured parent is trusted; these two directories are sidecar-owned.
    sidecar_dir.parent.mkdir(parents=True, exist_ok=True)
    for path in (sidecar_dir, queue_dir):
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = _sidecar_attr("_open_directory")(path)
        try:
            os.fchmod(fd, 0o700)
        finally:
            os.close(fd)


def load_config(config_path: str | None = None) -> dict[str, Any]:
    """Load configuration from file or create template if missing."""
    if config_path:
        config_file = Path(config_path)
    else:
        config_file = _sidecar_attr("get_sidecar_dir")() / "config.json"

    if not config_file.exists():
        ensure_dirs()
        template = {
            "api_url": "https://your-server",
            "api_key": "your-secret-key",
            "heartbeat_seconds": 60,
            "providers": ["all"],
            "retry_attempts": 3,
            "retry_backoff_seconds": 5,
            "queue_max_size_mb": 10,
            "log_level": "INFO",
            "log_file_enabled": True,
        }
        # Write with owner-only permissions: the file holds the ingest API
        # key, so a world-readable default umask (0644) would let any local
        # user on the box read the secret.
        body = json.dumps(template, indent=2).encode("utf-8")
        flags = os.O_CREAT | os.O_WRONLY | os.O_EXCL
        try:
            fd = os.open(str(config_file), flags, 0o600)
        except FileExistsError:
            # Created by another process between exists() and open(); fall
            # through to the normal "config exists" path on next call.
            pass
        else:
            with os.fdopen(fd, "wb") as f:
                f.write(body)
        try:
            os.chmod(config_file, 0o600)
        except OSError:
            pass  # best-effort on platforms without POSIX perms
        print(f"ERROR: Config file created at {config_file}")
        print("Please edit and add your api_url and api_key")
        sys.exit(1)

    try:
        with open(config_file) as f:
            config = json.load(f)
    except json.JSONDecodeError as e:
        print(f"ERROR: Invalid JSON in config file: {e}")
        sys.exit(1)
    except Exception as e:
        print(f"ERROR: Cannot read config file: {e}")
        sys.exit(1)

    # Environment variable overrides (useful for dev / docker / CI without
    # editing the config file). INGEST_API_KEY is the server-side name for
    # the same secret, so sourcing the project .env file works for both.
    if os.environ.get("RUNWAY_API_URL"):
        config["api_url"] = os.environ["RUNWAY_API_URL"]
    api_key_env = os.environ.get("RUNWAY_API_KEY") or os.environ.get("INGEST_API_KEY")
    if api_key_env:
        config["api_key"] = api_key_env

    # Validate required fields
    missing = [f for f in REQUIRED_CONFIG_FIELDS if f not in config or not config[f]]
    if missing:
        print(f"ERROR: Missing required config fields: {', '.join(missing)}")
        print(f"Config file: {config_file}")
        print("Tip: you can also set RUNWAY_API_URL / RUNWAY_API_KEY env vars.")
        sys.exit(1)

    try:
        config["api_url"] = server_http.validate_server_url(config["api_url"], base=True)
    except server_http.ServerURLError as exc:
        print(f"ERROR: {exc}")
        sys.exit(1)

    # Apply defaults for optional fields
    for key, value in DEFAULT_CONFIG.items():
        if key not in config:
            config[key] = value

    return config


# --- Logging Setup ---


def setup_logging(log_level: str, file_enabled: bool) -> None:
    """Configure logging with console and optional file output."""
    from logging.handlers import RotatingFileHandler

    # Respect TZ env var so log timestamps render in the user's local zone
    # rather than the host default. `make sidecar` exports .env into the
    # process env, so TZ propagates from there; in Docker the container env
    # provides it; on a bare invocation, the OS-level TZ wins.
    if hasattr(time, "tzset"):
        time.tzset()

    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stdout)]

    if file_enabled:
        ensure_dirs()
        log_path = get_log_path()
        file_handler = RotatingFileHandler(
            # UTF-8 explicitly: the default is the locale code page (cp1252 on
            # Windows), which cannot encode the warning glyphs and emoji some
            # log lines carry — a log record would take the process down.
            log_path,
            mode="a",
            maxBytes=5 * 1024 * 1024,
            backupCount=3,
            encoding="utf-8",
        )
        file_handler.setFormatter(
            logging.Formatter("%(asctime)s - %(name)s - %(levelname)s - %(message)s")
        )
        handlers.append(file_handler)

    for handler in handlers:
        handler.addFilter(_RedactingFilter())

    _facade()._BASE_LOG_LEVEL = log_level.upper() if log_level.upper() in LOG_LEVELS else "INFO"
    logging.basicConfig(
        level=getattr(logging, _effective_log_level(), logging.INFO),
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
        handlers=handlers,
        force=True,
    )


def _effective_log_level() -> str:
    sidecar = _facade()
    return sidecar._LOG_LEVEL_SERVER or sidecar._BASE_LOG_LEVEL


def _apply_server_log_level(value: Any) -> bool:
    """Adopt the dashboard's log level (None/unknown = fall back to the startup level).

    Takes effect immediately, without a restart. Returns True when the level changed."""
    sidecar = _facade()
    wanted = value.upper() if isinstance(value, str) and value.upper() in LOG_LEVELS else None
    before = _effective_log_level()
    sidecar._LOG_LEVEL_SERVER = wanted
    after = _effective_log_level()
    if after == before:
        return False
    logging.getLogger().setLevel(getattr(logging, after, logging.INFO))
    logging.info(
        f"Log level is now {after} ({'set from the dashboard' if wanted else 'startup default'})"
    )
    return True


# --- Platform Utilities ---


def get_platform_data_dir(app_name: str) -> Path:
    """Get the platform-specific directory for user data."""
    system = platform.system()
    home = Path.home()

    if system == "Windows":
        local_app_data = os.getenv("LOCALAPPDATA")
        if local_app_data:
            return Path(local_app_data) / app_name
        return home / "AppData/Local" / app_name
    if system == "Darwin":
        return home / "Library/Application Support" / app_name
    xdg_data_home = os.getenv("XDG_DATA_HOME")
    if xdg_data_home:
        return Path(xdg_data_home) / app_name
    return home / ".local/share" / app_name


def get_platform_config_dir(app_name: str) -> Path:
    """Get the platform-specific directory for user configuration."""
    if app_name == "runway":
        override = os.getenv("RUNWAY_CONFIG_DIR")
        if override:
            return Path(override)

    system = platform.system()
    home = Path.home()

    if system == "Windows":
        app_data = os.getenv("APPDATA")
        if app_data:
            return Path(app_data) / app_name
        return home / "AppData/Roaming" / app_name
    if system == "Darwin":
        return home / "Library/Application Support" / app_name
    xdg_config_home = os.getenv("XDG_CONFIG_HOME")
    if xdg_config_home:
        return Path(xdg_config_home) / app_name
    return home / ".config" / app_name


def resolve_path(path_str: str) -> Path | None:
    """Resolve registry placeholders; ``None`` skips a path whose ``{{ENV:NAME}}`` is unset."""
    if path_str.startswith("~"):
        path_str = os.path.expanduser(path_str)

    if (path_str := local_paths.expand_env_placeholders(path_str)) is None:
        return None

    if match := re.search(r"{{CONFIG_DIR:([^}]+)}}", path_str):
        path_str = path_str.replace(match[0], str(get_platform_config_dir(match[1])))

    if match := re.search(r"{{DATA_DIR:([^}]+)}}", path_str):
        path_str = path_str.replace(match[0], str(get_platform_data_dir(match[1])))

    return Path(path_str)
