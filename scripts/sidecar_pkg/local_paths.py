"""Local sidecar paths shared by background collection and foreground authorization."""

from __future__ import annotations

import logging
import os
import platform
import re
from pathlib import Path
from typing import Any

LOGIN_DIR_CONFIG_KEYS = {"CLAUDE_CONFIG_DIR": "claude_config_dirs", "CODEX_HOME": "codex_home"}
LOGIN_DIR_EXTRAS: dict[str, list[str]] = {}


def get_sidecar_dir() -> Path:
    """Get the sidecar configuration directory.

    Honours RUNWAY_CONFIG_DIR for parity with the server (set via .env in
    dev) so `make dev` and `make sidecar` share the same project-local
    config when invoked from the repo. Falls back to the platform default
    otherwise.
    """
    override = os.getenv("RUNWAY_CONFIG_DIR")
    if override:
        return Path(override) / "sidecar"
    return _platform_sidecar_dir()


def _platform_sidecar_dir() -> Path:
    if platform.system() == "Windows":
        app_data = os.getenv("APPDATA")
        if app_data:
            return Path(app_data) / "runway" / "sidecar"
        return Path.home() / "AppData" / "Roaming" / "runway" / "sidecar"
    return Path.home() / ".config" / "runway" / "sidecar"


def is_default_sidecar_dir(path: Path) -> bool:
    """True when ``path`` is the directory used without ``RUNWAY_CONFIG_DIR``."""
    return path.resolve() == _platform_sidecar_dir().resolve()


def get_config_path() -> Path:
    """Return the local sidecar configuration file."""
    return get_sidecar_dir() / "config.json"


def split_dirs(value: Any) -> list[str]:
    if isinstance(value, str):
        value = value.split(",")
    if not isinstance(value, list | tuple):
        return []
    return [v.strip() for v in value if isinstance(v, str) and v.strip()]


def configure_login_dirs(config: dict[str, Any]) -> None:
    """Pick up the per-CLI extra login dirs from the sidecar's local config."""
    LOGIN_DIR_EXTRAS.clear()
    for env_name, key in LOGIN_DIR_CONFIG_KEYS.items():
        dirs = split_dirs(config.get(key))
        if dirs:
            LOGIN_DIR_EXTRAS[env_name] = dirs


def local_keychain_login_dirs() -> list[Path]:
    """Only local env/config can authorize additional Claude Keychain targets."""
    values = [
        *split_dirs(os.getenv("CLAUDE_CONFIG_DIR", "")),
        *LOGIN_DIR_EXTRAS.get("CLAUDE_CONFIG_DIR", []),
    ]
    return list(dict.fromkeys(Path(os.path.expanduser(value)).resolve() for value in values))


def expand_env_placeholders(path_str: str) -> str | None:
    """Expand ``{{ENV:NAME}}`` to the environment variable ``NAME``.

    ``None`` when ``NAME`` is unset or empty: the caller skips the whole path, since an
    empty prefix would turn ``{{ENV:X}}/config.json`` into ``/config.json``.
    """
    for match in re.finditer(r"{{ENV:([^}]+)}}", path_str):
        value = os.environ.get(match.group(1), "").strip()
        if not value:
            logging.debug("Skipping %s: %s is unset or empty", path_str, match.group(1))
            return None
        path_str = path_str.replace(match.group(0), os.path.expanduser(value))
    return path_str
