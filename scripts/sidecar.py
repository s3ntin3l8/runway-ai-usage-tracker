#!/usr/bin/env python3
"""
Runway Sidecar (Generated) - Token and Local Data Collector

Architecture:
- Data-driven collection based on a central registry.
- Extracts tokens/cookies from local files, keychain, and Credential Manager.
- Reads local data files (SQLite DBs, JSON logs).
- Sends data to Runway server via /api/v1/fleet/ingest.

IMPORTANT: This sidecar does NOT make API calls directly.
All API calls are done by the server using tokens we provide.
"""

import argparse
import atexit
import datetime
import json
import logging
import os
import platform
import re
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

# When invoked as `python scripts/sidecar.py`, Python sets sys.path[0] to
# scripts/, so `from scripts.sidecar_pkg.*` (used for event extractor lazy
# imports below) cannot resolve. Prepend the repo root so the package is found.
_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from scripts.sidecar_pkg import account_discovery as _account_discovery
from scripts.sidecar_pkg import collection_run as _collection_run
from scripts.sidecar_pkg import config_logging as _config_logging
from scripts.sidecar_pkg import credential_origin as _credential_origin
from scripts.sidecar_pkg import generic_collector as _generic_collector
from scripts.sidecar_pkg import local_paths, registry_baked
from scripts.sidecar_pkg import opencode_credentials as _opencode_credentials
from scripts.sidecar_pkg import pid_http as _pid_http
from scripts.sidecar_pkg import provider_events as _provider_events
from scripts.sidecar_pkg.local_paths import (
    get_sidecar_dir,
    local_keychain_login_dirs,
)

# Bound early: _resolve_sidecar_version() calls it while the module initializes.
_subprocess_creationflags = _pid_http._subprocess_creationflags


def _resolve_sidecar_version() -> str:
    """Source-of-truth for the sidecar version reported to the server.

    Looks for `package.json` next to the running code: under
    `sys._MEIPASS` for PyInstaller-frozen binaries (the spec files bundle
    it as a data file), and at the repo root when running from source.
    Falls back to the baked constant only if neither path resolves.

    Frozen binaries report exactly what the build stamped — release binaries
    carry a plain `X.Y.Z`; the edge workflow stamps `X.Y.Z+edge.<sha>`. A
    from-source run instead self-classifies from its git position: `main` is
    the edge line and `vX.Y.Z` tags are positions on it, so a checkout sitting
    past the latest release tag is running edge code and gets the same
    `+edge.<sha>` stamp an edge binary would (see `_from_source_edge_suffix`).
    """
    base = _SIDECAR_VERSION_FALLBACK
    meipass = getattr(sys, "_MEIPASS", None)
    candidates: list[Path] = []
    if meipass:
        candidates.append(Path(meipass) / "package.json")
    candidates.append(_REPO_ROOT / "package.json")
    for pkg_json in candidates:
        if pkg_json.is_file():
            try:
                with open(pkg_json) as _f:
                    version = json.load(_f).get("version")
            except (OSError, ValueError):
                continue
            if isinstance(version, str) and version:
                base = version
                break
    if meipass:
        # Frozen build — trust the stamp baked in at build time.
        return base
    return base + _from_source_edge_suffix()


def _from_source_edge_suffix() -> str:
    """`+edge.<sha>` when this source checkout is past the latest release tag.

    Trunk-based model: `main` is the edge line and `vX.Y.Z` tags are positions
    on it. A from-source run sitting exactly on a clean release tag is that
    release (stable); anything ahead of it — or untagged, or dirty — is edge
    code, mirroring what the edge build stamps. Returns '' when git is
    unavailable or the position can't be determined, so we never mislabel.
    """
    try:
        result = subprocess.run(
            [
                "git",
                "-C",
                str(_REPO_ROOT),
                "describe",
                "--tags",
                "--match",
                "v*",
                "--long",
                "--dirty",
                "--always",
            ],
            capture_output=True,
            text=True,
            timeout=3,
            creationflags=_subprocess_creationflags(),
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    if result.returncode != 0:
        return ""
    desc = result.stdout.strip()
    # 'vX.Y.Z-<ahead>-g<sha>' (+ optional '-dirty'); ahead==0 and clean ⇒ on the tag.
    m = re.match(r"^v.+-(\d+)-g([0-9a-f]+)(-dirty)?$", desc)
    if m:
        ahead, sha, dirty = int(m.group(1)), m.group(2), m.group(3)
        return "" if (ahead == 0 and not dirty) else f"+edge.{sha}"
    # No reachable v* tag: bare '<sha>' (+ optional '-dirty') ⇒ edge/dev checkout.
    m = re.match(r"^([0-9a-f]{7,})(?:-dirty)?$", desc)
    if m:
        return f"+edge.{m.group(1)[:12]}"
    return ""


_SIDECAR_VERSION_FALLBACK = (
    "0.13.0"  # last-resort default; release flow keeps package.json authoritative
)
_SIDECAR_VERSION = _resolve_sidecar_version()


# The generated registry lives in its own module; re-export it here so existing
# ``sidecar.__REGISTRY__`` readers and tests keep working. Listed in __all__.
__REGISTRY__ = registry_baked.__REGISTRY__


# Re-exported names moved to sidecar_pkg.config_logging. Assignments keep
# sidecar.<name> importable and patchable by existing tests and callers.
DEFAULT_CONFIG = _config_logging.DEFAULT_CONFIG
REQUIRED_CONFIG_FIELDS = _config_logging.REQUIRED_CONFIG_FIELDS
LOG_LEVELS = _config_logging.LOG_LEVELS
get_queue_dir = _config_logging.get_queue_dir
get_log_path = _config_logging.get_log_path
_LOG_LINE_LIMIT = _config_logging._LOG_LINE_LIMIT
_LOG_SECRET_PATTERNS = _config_logging._LOG_SECRET_PATTERNS
redact_log_text = _config_logging.redact_log_text
_RedactingFilter = _config_logging._RedactingFilter
_tail_log = _config_logging._tail_log
get_pid_file_path = _config_logging.get_pid_file_path
get_hostname = _config_logging.get_hostname
ensure_dirs = _config_logging.ensure_dirs
load_config = _config_logging.load_config
setup_logging = _config_logging.setup_logging
_effective_log_level = _config_logging._effective_log_level
_apply_server_log_level = _config_logging._apply_server_log_level
get_platform_data_dir = _config_logging.get_platform_data_dir
get_platform_config_dir = _config_logging.get_platform_config_dir
resolve_path = _config_logging.resolve_path


# Re-exported names moved to sidecar_pkg.pid_http. Assignments keep
# sidecar.<name> importable and patchable by existing tests and callers.
_pid_is_alive = _pid_http._pid_is_alive
_process_start_token = _pid_http._process_start_token
_pid_id_path = _pid_http._pid_id_path
_unlink_quietly = _pid_http._unlink_quietly
_write_pid_id_file = _pid_http._write_pid_id_file
_pid_was_recycled = _pid_http._pid_was_recycled
write_pid_file = _pid_http.write_pid_file
remove_pid_file = _pid_http.remove_pid_file
cleanup = _pid_http.cleanup
signal_handler = _pid_http.signal_handler
setup_signal_handlers = _pid_http.setup_signal_handlers
_open_directory = _pid_http._open_directory
build_ssl_context = _pid_http.build_ssl_context
health_check = _pid_http.health_check
http_post_signed = _pid_http.http_post_signed
http_post_signed_with_retry = _pid_http.http_post_signed_with_retry
human_delta = _pid_http.human_delta
_frozen_runtime_missing = _pid_http._frozen_runtime_missing

# Re-exported names moved to sidecar_pkg.account_discovery. Assignments keep
# sidecar.<name> importable and patchable by existing tests and callers.
_claude_login_paths = _account_discovery._claude_login_paths
_codex_login_paths = _account_discovery._codex_login_paths
_minimax_code_login_paths = _account_discovery._minimax_code_login_paths
get_windows_credential = _account_discovery.get_windows_credential
discover_anthropic_email = _account_discovery.discover_anthropic_email
discover_anthropic_oauth_email = _account_discovery.discover_anthropic_oauth_email
_decode_id_token_email = _account_discovery._decode_id_token_email
_gemini_account_email = _account_discovery._gemini_account_email
_AG_PRE_EXPIRY_WARNING_SECONDS = _account_discovery._AG_PRE_EXPIRY_WARNING_SECONDS
_ag_account_email = _account_discovery._ag_account_email
_discover_antigravity_db_paths = _account_discovery._discover_antigravity_db_paths
_codex_account_email = _account_discovery._codex_account_email
_ACCOUNT_IDENTITIES = _account_discovery._ACCOUNT_IDENTITIES
_GLOBAL_RESET_ANCHORS = _account_discovery._GLOBAL_RESET_ANCHORS
_CREDENTIAL_CACHE = _account_discovery._CREDENTIAL_CACHE
_CREDENTIAL_DISCOVERY_STATE = _account_discovery._CREDENTIAL_DISCOVERY_STATE
_get_credential_cache = _account_discovery._get_credential_cache
_EVENT_WATERMARK_ALIASES = _account_discovery._EVENT_WATERMARK_ALIASES
_IDENTITY_REPORT = _account_discovery._IDENTITY_REPORT
_MINIMAX_CODE_STORES_READ = _account_discovery._MINIMAX_CODE_STORES_READ
_EVENT_PROVIDERS = _account_discovery._EVENT_PROVIDERS
_EVENT_IDENTITY_PROVIDER = _account_discovery._EVENT_IDENTITY_PROVIDER
_PASS_THROUGH_EVENT_PROVIDERS = _account_discovery._PASS_THROUGH_EVENT_PROVIDERS
_PASS_THROUGH_PROVIDER_PREFIX = _account_discovery._PASS_THROUGH_PROVIDER_PREFIX
_is_pass_through_provider = _account_discovery._is_pass_through_provider
_LEGACY_EVENT_ACCOUNT_DISCOVERY = _account_discovery._LEGACY_EVENT_ACCOUNT_DISCOVERY
_collect_claude_session_names = _account_discovery._collect_claude_session_names
_collect_opencode_session_names = _account_discovery._collect_opencode_session_names
_collect_hermes_session_names = _account_discovery._collect_hermes_session_names
_collect_minimax_code_session_names = _account_discovery._collect_minimax_code_session_names
_collect_codex_session_names = _account_discovery._collect_codex_session_names
_collect_antigravity_session_names = _account_discovery._collect_antigravity_session_names
_SESSION_NAME_COLLECTORS = _account_discovery._SESSION_NAME_COLLECTORS
_collect_session_names_for_provider = _account_discovery._collect_session_names_for_provider

# Re-exported names moved to sidecar_pkg.provider_events. Assignments keep
# sidecar.<name> importable and patchable by existing tests and callers.
_extract_events_for_provider = _provider_events._extract_events_for_provider
_CANONICAL_MAP_LOADERS = _provider_events._CANONICAL_MAP_LOADERS
_build_canonical_hints_for_provider = _provider_events._build_canonical_hints_for_provider
_extract_directory_events = _provider_events._extract_directory_events
_make_account_extractor = _provider_events._make_account_extractor
_make_account_extractor_opencode = _provider_events._make_account_extractor_opencode
_make_account_extractor_antigravity = _provider_events._make_account_extractor_antigravity
_make_account_extractor_hermes = _provider_events._make_account_extractor_hermes
_make_account_extractor_minimax_code = _provider_events._make_account_extractor_minimax_code
__extract_provider_id = _provider_events.__extract_provider_id
_opencode_account_email = _provider_events._opencode_account_email
_opencode_account_json_paths = _provider_events._opencode_account_json_paths
_opencode_local_key_binding = _provider_events._opencode_local_key_binding

# Re-exported names moved to sidecar_pkg.credential_origin. Assignments keep
# sidecar.<name> importable and patchable by existing tests and callers.
resolve_paths = _credential_origin.resolve_paths
has_unexpired_token = _credential_origin.has_unexpired_token
expand_file_rule_paths = _credential_origin.expand_file_rule_paths
credential_origin_for_provider = _credential_origin.credential_origin_for_provider
_FINGERPRINT_KEY_FIELDS = _credential_origin._FINGERPRINT_KEY_FIELDS
_STABLE_SUBJECT_FIELDS = _credential_origin._STABLE_SUBJECT_FIELDS
fingerprinted_credential_origin = _credential_origin.fingerprinted_credential_origin
parse_simple_yaml = _credential_origin.parse_simple_yaml
read_kimi_cli_device_id = _credential_origin.read_kimi_cli_device_id
_is_expiry_key = _credential_origin._is_expiry_key
expiry_seconds = _credential_origin.expiry_seconds
_expiry_seconds = _credential_origin._expiry_seconds
_record_expiry = _credential_origin._record_expiry
_key_glob = _credential_origin._key_glob
_strip_jsonc = _credential_origin._strip_jsonc
_KEYLESS_FILES_LOGGED = _credential_origin._KEYLESS_FILES_LOGGED
_log_keyless_file_once = _credential_origin._log_keyless_file_once

# Re-exported names moved to sidecar_pkg.generic_collector. Assignments keep
# sidecar.<name> importable and patchable by existing tests and callers.
_SERVER_IDENTITY_PROVIDERS = _generic_collector._SERVER_IDENTITY_PROVIDERS
custom_login_dirs = _generic_collector.custom_login_dirs
_file_rule_paths_with_opencode_v2 = _generic_collector._file_rule_paths_with_opencode_v2
GenericCollector = _generic_collector.GenericCollector
_discover_anthropic_log_paths = _generic_collector._discover_anthropic_log_paths
_discover_codex_log_paths = _generic_collector._discover_codex_log_paths
_discover_gemini_log_paths = _generic_collector._discover_gemini_log_paths
_discover_opencode_db_path = _generic_collector._discover_opencode_db_path
_grok_auth_scope_entry = _generic_collector._grok_auth_scope_entry
_grok_account_identity = _generic_collector._grok_account_identity
_discover_grok_updates_paths = _generic_collector._discover_grok_updates_paths
_discover_hermes_db_paths = _generic_collector._discover_hermes_db_paths
_hermes_account_identity = _generic_collector._hermes_account_identity
_reset_minimax_cursor_state = _generic_collector._reset_minimax_cursor_state
_discover_minimax_code_db_paths = _generic_collector._discover_minimax_code_db_paths
_minimax_code_account_identity = _generic_collector._minimax_code_account_identity

# Facade surface kept on sidecar for moved helpers and tests that patch it.
v2_db_for_auth = _opencode_credentials.v2_db_for_auth

# Re-exported names moved to sidecar_pkg.collection_run. Assignments keep
# sidecar.<name> importable and patchable by existing tests and callers.
_credential_health_observations = _collection_run._credential_health_observations
_MAX_HINT_PROVIDERS = _collection_run._MAX_HINT_PROVIDERS
_apply_resolved_hints = _collection_run._apply_resolved_hints
_post_credential_manifest = _collection_run._post_credential_manifest
CollectionResult = _collection_run.CollectionResult
run_collection = _collection_run.run_collection
_commit_session_names = _collection_run._commit_session_names
_discard_session_names = _collection_run._discard_session_names

# Bound to the current runner, so replacement on local config reload is observed.
_CLAUDE_KEYCHAIN_PERMISSION: Callable[[], bool] | None = None


def _claude_keychain_renewal_enabled() -> bool:
    return _CLAUDE_KEYCHAIN_PERMISSION is not None and _CLAUDE_KEYCHAIN_PERMISSION() is True


def _make_keep_alive_renewers() -> list:
    from scripts.sidecar_pkg.anthropic_renewer import AnthropicRenewer
    from scripts.sidecar_pkg.claude_keychain_renewer import KeychainRenewer
    from scripts.sidecar_pkg.codex_renewer import CodexRenewer
    from scripts.sidecar_pkg.keep_alive import is_enabled
    from scripts.sidecar_pkg.minimax_code_renewer import MiniMaxCodeRenewer
    from scripts.sidecar_pkg.xai_renewer import XaiRenewer

    return [
        XaiRenewer(),
        AnthropicRenewer(
            _claude_login_paths,
            keychain=KeychainRenewer(
                local_keychain_login_dirs,
                lambda: _claude_keychain_renewal_enabled() and is_enabled("anthropic"),
            ),
        ),
        CodexRenewer(_codex_login_paths),
        MiniMaxCodeRenewer(_minimax_code_login_paths),
    ]


def _agy_keychain_value():
    """The agy credential from the macOS Keychain, or None when it is not
    available here (no local consent, or no entry)."""
    from scripts.sidecar_pkg import agy_keychain
    from scripts.sidecar_pkg import source_consent as consent
    from scripts.sidecar_pkg.keychain_client import registry_group
    from scripts.sidecar_pkg.macos_keychain_store import read_secret

    rule = agy_keychain.rule()
    if rule is None or consent.POLICY.ticket(agy_keychain.SOURCE_ID) is None:
        return None
    try:
        with consent.rule_scope("antigravity", rule):
            return read_secret(
                agy_keychain.SERVICE,
                agy_keychain.ACCOUNT,
                group=registry_group(agy_keychain.SERVICE),
            )
    except Exception:
        logging.debug("macOS Keychain credential unavailable")
        return None


def _make_keep_alive_thread():
    from scripts.sidecar_pkg import agy_keychain, keep_alive

    # The macOS Keychain entry the agy CLI keeps its login in is read through
    # the consent map, so the keep-alive takes it as a reader instead of
    # importing it - the consent map leads back to the sidecar, and the import
    # would close a cycle.
    keep_alive.set_agy_credential_reader(lambda: agy_keychain.state(_agy_keychain_value))
    return keep_alive.KeepAliveThread(renewers=_make_keep_alive_renewers())


def _keep_alive_provider_names() -> list[str]:
    """Every login id keep-alive can renew: the renewers plus the built-in agy cycle."""
    from scripts.sidecar_pkg.keep_alive import AGY_PROVIDER

    return [AGY_PROVIDER, *(r.name for r in _make_keep_alive_renewers())]


def _keep_alive_controller():
    from scripts.sidecar_pkg.keep_alive import KeepAliveController

    return KeepAliveController(_make_keep_alive_thread, _keep_alive_provider_names)


_KEEP_ALIVE = _keep_alive_controller()

# Global state for daemon mode
_daemon_running = False
_hostname: str | None = None
_windows_cred_cache: dict = {}
_windows_cred_ttl_seconds: int = 300
# Update channel the server tells us to track ("stable" | "beta" | "edge"), refreshed
# from each /fleet/ingest response. None until the first successful check-in;
# the update-check thread then falls back to the channel inferred from our own
# version string.
_UPDATE_CHANNEL: str | None = None
# Auto-update preference, resolved with "local override wins" precedence:
#   _AUTO_UPDATE_LOCAL  — explicit local config (`auto_update`); None = defer to server.
#   _AUTO_UPDATE_SERVER — fleet-wide flag from the /fleet/ingest response.
# Effective value comes from _auto_update_enabled().
_AUTO_UPDATE_LOCAL: bool | None = None
_AUTO_UPDATE_SERVER: bool = False
# Where that server value came from: "fleet" or "sidecar override".
_AUTO_UPDATE_SERVER_SOURCE: str = "fleet"
# Called when a check-in changes the fleet auto-update flag or channel, so the
# update-check thread (which runs its first check before any check-in has landed)
# re-checks right away instead of waiting a day. Set by whichever thread owns it.
_UPDATE_RECHECK: Callable[[], None] | None = None


def _auto_update_enabled() -> bool:
    """Effective auto-update setting: explicit local config overrides the server."""
    return auto_update_decision()[0]


def auto_update_decision(local: Any = None) -> tuple[bool, str]:
    """(enabled, source) of the effective auto-update setting.

    Source is "config.json", "fleet" or "sidecar override". The tray passes its
    own (hot-reloadable) ``auto_update`` config value as *local*.
    """
    if local is None:
        local = _AUTO_UPDATE_LOCAL
    if local is not None:
        return bool(local), "config.json"
    return _AUTO_UPDATE_SERVER, _AUTO_UPDATE_SERVER_SOURCE


def logged_auto_update_decision(local: Any = None) -> tuple[bool, str] | None:
    """:func:`auto_update_decision` for the update-check log line.

    None until a check-in has delivered the server's value (unless ``config.json``
    decides), so the default is never logged as the fleet's choice."""
    enabled, source = auto_update_decision(local)
    if source != "config.json" and _UPDATE_CHANNEL is None:
        return None
    return enabled, source


# Level the sidecar was started with (config.json "log_level"; the tray app uses INFO).
_BASE_LOG_LEVEL: str = "INFO"
# Dashboard override for the level, from the /fleet/ingest response. None = use the base level.
_LOG_LEVEL_SERVER: str | None = None

# Claude Code OpenTelemetry (~/.claude/settings.json env block), local override wins:
#   _CLAUDE_TELEMETRY_LOCAL  — explicit local config (`claude_telemetry`); None = defer to server.
#   _CLAUDE_TELEMETRY_SERVER — effective flag from the /fleet/ingest response.
_CLAUDE_TELEMETRY_LOCAL: bool | None = None
_CLAUDE_TELEMETRY_SERVER: bool = False
_CLAUDE_TELEMETRY_STATUS: str = "disabled"
_TELEMETRY_SYNC_CACHE: dict[str, Any] = {}


def _claude_telemetry_enabled() -> bool:
    """Effective Claude Code telemetry setting: explicit local config overrides the server."""
    return (
        _CLAUDE_TELEMETRY_LOCAL if _CLAUDE_TELEMETRY_LOCAL is not None else _CLAUDE_TELEMETRY_SERVER
    )


def _sync_claude_telemetry() -> str:
    """Apply the effective Claude Code telemetry setting and record its status."""
    global _CLAUDE_TELEMETRY_STATUS
    from scripts.sidecar_pkg.claude_telemetry import (
        default_settings_path,
        default_state_path,
        settings_stat_sig,
        sync_claude_telemetry,
    )

    enabled = _claude_telemetry_enabled()
    settings_file = default_settings_path()
    state_file = default_state_path()
    sig = (enabled, settings_stat_sig(settings_file), settings_stat_sig(state_file))
    if _TELEMETRY_SYNC_CACHE.get("key") == sig:
        return _CLAUDE_TELEMETRY_STATUS

    already_warned = _TELEMETRY_SYNC_CACHE.get("warned") == sig
    status = sync_claude_telemetry(enabled, warn=not already_warned)
    _CLAUDE_TELEMETRY_STATUS = status
    if status == "error":
        # Never cache "error" as settled so the next heartbeat retries once the cause clears;
        # track the warned signature separately so repeated failures still log only once.
        _TELEMETRY_SYNC_CACHE.pop("key", None)
        _TELEMETRY_SYNC_CACHE["warned"] = sig
    else:
        _TELEMETRY_SYNC_CACHE["key"] = (
            enabled,
            settings_stat_sig(settings_file),
            settings_stat_sig(state_file),
        )
        _TELEMETRY_SYNC_CACHE.pop("warned", None)
    return _CLAUDE_TELEMETRY_STATUS


def _auto_update_skip_reason() -> str | None:
    """Why an available update is not installed automatically (None = it will be)."""
    enabled, source = auto_update_decision()
    if enabled:
        return None
    src = {"fleet": "the fleet default", "sidecar override": "the sidecar override"}.get(
        source, source
    )
    return f"Auto-update is off (set by {src})"


def _reported_update_settings() -> tuple[str | None, bool | None]:
    """(channel, auto-update) this sidecar effectively uses, for the dashboard to show.

    None until the first check-in has delivered the fleet's values (unless config.json sets
    auto-update itself), so a default is never reported as if it were a choice."""
    synced = _UPDATE_CHANNEL is not None
    # The env var is explicit operator intent, so unlike auto-update it is reported even
    # before the first check-in has synced the fleet's values.
    channel = os.environ.get("RUNWAY_UPDATE_CHANNEL") or _UPDATE_CHANNEL
    auto = _auto_update_enabled() if (synced or _AUTO_UPDATE_LOCAL is not None) else None
    return channel, auto


# Re-exported names that tests and callers reach as ``sidecar.<name>``.
from scripts.sidecar_pkg.offline_queue import (  # noqa: E402
    _TOKEN_ONLY_UNITS,
    _check_queue_snapshot,
    _open_queue_file,
    _queue_limit_mb,
    _queue_names,
    _replay_queue_lines,
    _sanitize_queue_line,
    _secure_queue_dir,
    _unlink_queue_file,
    queue_flush,
    queue_push,
    queue_rotate,
    strip_credentials,
)

# CLIs that relocate their whole state dir via an env var. A sidecar running as a
# service does not inherit the user's shell env, so each also has a local config
# key (comma-separated string or list) that is searched in addition to the env var.
_LOGIN_DIR_REMOTE: dict[str, list[str]] = {"claude_config_dirs": [], "codex_home": []}
_LOGIN_DIR_SERVER: tuple[str, str] | None = None
_LOGIN_DIR_LOCK = threading.RLock()


def scope_login_dirs(config: dict[str, Any]) -> None:
    """Never carry Fleet directories over to a different pairing/deployment."""
    global _LOGIN_DIR_SERVER, _LOGIN_DIR_REMOTE
    target = (
        os.environ.get("RUNWAY_API_URL") or config.get("api_url", ""),
        os.environ.get("RUNWAY_API_KEY") or config.get("api_key", ""),
    )
    with _LOGIN_DIR_LOCK:
        if _LOGIN_DIR_SERVER is not None and target != _LOGIN_DIR_SERVER:
            _LOGIN_DIR_REMOTE = {"claude_config_dirs": [], "codex_home": []}
        _LOGIN_DIR_SERVER = target


def apply_remote_login_dirs(value: Any, request_target: tuple[str, str] | None = None) -> bool:
    """Replace an entire validated snapshot, preserving it on invalid responses."""
    from app.core.login_dirs import clean_login_dirs

    global _LOGIN_DIR_REMOTE
    try:
        new = clean_login_dirs(value)
    except ValueError:
        logging.warning("Ignoring invalid Fleet login directories")
        return False
    with _LOGIN_DIR_LOCK:
        if request_target is not None and request_target != _LOGIN_DIR_SERVER:
            return False
        changed = new != _LOGIN_DIR_REMOTE
        _LOGIN_DIR_REMOTE = new
        return changed


def login_directory_report() -> dict[str, Any]:
    """Directory candidates (even missing ones), without inspecting credential contents."""
    searched: dict[str, list[str]] = {}
    for provider, env in (("anthropic", "CLAUDE_CONFIG_DIR"), ("chatgpt", "CODEX_HOME")):
        roots = [*custom_login_dirs(env)]
        rules = __REGISTRY__["providers"].get(provider, {}).get("rules", [])
        for rule in rules:
            if rule.get("type") == "file":
                for raw in rule.get("paths", []):
                    roots.extend(path.parent for path in resolve_paths(raw))
        roots.extend(
            (
                Path.home() / (".claude" if provider == "anthropic" else ".codex"),
                Path.home() / ".config" / ("claude" if provider == "anthropic" else "codex"),
            )
        )
        searched[provider] = list(dict.fromkeys(str(path) for path in roots))[:128]
    return {
        "applied": {key: list(paths) for key, paths in _LOGIN_DIR_REMOTE.items()},
        "searched": searched,
    }


def configure_login_dirs(config: dict[str, Any]) -> None:
    """Pick up local CLI directories and scope Fleet's additions to this server."""
    if "api_url" in config or "api_key" in config:
        scope_login_dirs(config)
    local_paths.configure_login_dirs(config)


# --- Browser Cookie Extraction (moved to sidecar_pkg/cookie_extractor.py) ---

# Re-exported names that tests and callers reach as ``sidecar.<name>``. Bound by
# assignment (not ``from ... import``) so each is a used definition; the shared
# block-tracking dicts keep their identity.
from scripts.sidecar_pkg import cookie_extractor as _cookie_extractor  # noqa: E402

SOURCE_BLOCK_REASONS = _cookie_extractor.SOURCE_BLOCK_REASONS
BrowserCookieExtractor = _cookie_extractor.BrowserCookieExtractor
_BlockedCookieStore = _cookie_extractor._BlockedCookieStore
_cookie_store_advice = _cookie_extractor._cookie_store_advice
_cookie_store_blocked = _cookie_extractor._cookie_store_blocked
_cookie_store_detail = _cookie_extractor._cookie_store_detail
_cookie_store_reason = _cookie_extractor._cookie_store_reason
_cookie_store_remedy = _cookie_extractor._cookie_store_remedy
_record_cookie_store_block = _cookie_extractor._record_cookie_store_block
_session_cookie_env_var = _cookie_extractor._session_cookie_env_var
blocked_source_entries = _cookie_extractor.blocked_source_entries
decrypt_chromium_cookie = _cookie_extractor.decrypt_chromium_cookie
report_cookie_stores = _cookie_extractor.report_cookie_stores
reset_cookie_store_tracking = _cookie_extractor.reset_cookie_store_tracking

# Public facade surface for the moved cookie names: tests and callers reach them
# as ``sidecar.<name>``. Listing them here marks the assignments as intentional
# re-exports (they are otherwise unused inside this module).
__all__ = [
    "SOURCE_BLOCK_REASONS",
    "__REGISTRY__",
    "BrowserCookieExtractor",
    "_BlockedCookieStore",
    "_TOKEN_ONLY_UNITS",
    "_check_queue_snapshot",
    "_cookie_store_advice",
    "_cookie_store_blocked",
    "_cookie_store_detail",
    "_cookie_store_reason",
    "_cookie_store_remedy",
    "_open_queue_file",
    "_queue_limit_mb",
    "_queue_names",
    "_record_cookie_store_block",
    "_replay_queue_lines",
    "_sanitize_queue_line",
    "_secure_queue_dir",
    "_session_cookie_env_var",
    "_unlink_queue_file",
    "blocked_source_entries",
    "decrypt_chromium_cookie",
    "queue_flush",
    "queue_push",
    "queue_rotate",
    "report_cookie_stores",
    "reset_cookie_store_tracking",
    "strip_credentials",
]


class DaemonRunner:
    """Owns the daemon lifecycle: collection loop, status tracking, threading."""

    def __init__(
        self,
        config: dict[str, Any],
        on_status_change: Callable[[str], None] | None = None,
    ) -> None:
        self._config = config
        from scripts.sidecar_pkg.source_consent import POLICY

        POLICY.configure(config)
        POLICY.configure_state(get_sidecar_dir() / "source-reads.json")
        from scripts.sidecar_pkg import source_protocol

        source_protocol.prepare(config, get_sidecar_dir() / "source-control.json")
        global _CLAUDE_KEYCHAIN_PERMISSION
        _CLAUDE_KEYCHAIN_PERMISSION = self._keychain_renewal_allowed
        # Heartbeat: how often the sidecar pings the server for instructions.
        # The server (via /fleet/ingest's poll_providers field) is the cadence
        # authority — it tells the sidecar which providers are due. A short
        # heartbeat keeps refresh-button latency low; per-provider poll
        # intervals (set in the dashboard) decide how often each provider is
        # actually scraped.
        self._heartbeat: int = config.get("heartbeat_seconds", 60)
        # Staleness threshold for the "warn if no cycle in 2× this" check below.
        # Not a polling cadence — the server controls that via /fleet/ingest's
        # poll_providers response field.
        self._staleness_threshold: int = 900
        self.on_status_change = on_status_change

        # Readable state attributes
        self.last_cycle_at: float | None = None
        self.last_sync_at: float | None = None
        self.last_upload_at: float | None = None
        self.last_metrics_count: int = 0
        self.last_events_count: int = 0
        self.last_http_code: int | None = None
        self.last_error: str | None = None

        # Internal state flags
        self._status_reason: str = "starting"  # "starting"|"success"|"queued"|"error"|"paused"
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._trigger_event = threading.Event()  # set to skip the inter-cycle sleep
        self._paused = False
        self._cycle_running = False  # guard against concurrent run_once() calls
        self._next_poll_providers: list[str] | None = None
        self._thread: threading.Thread | None = None

    # ------------------------------------------------------------------
    # Status property (computed)
    # ------------------------------------------------------------------

    def _keychain_renewal_allowed(self) -> bool:
        from scripts.sidecar_pkg.source_consent import POLICY

        return self._config.get("claude_keychain_renewal") is True and POLICY.renewal_allowed()

    @property
    def status(self) -> str:
        """Return one of: 'starting' | 'ok' | 'warn' | 'err' | 'paused'."""
        with self._lock:
            reason = self._status_reason

        if reason == "starting":
            return "starting"
        if reason == "paused":
            return "paused"
        if reason == "error":
            return "err"
        if reason == "queued":
            return "warn"
        # reason == "success"
        # Check staleness: warn if last cycle was more than 2× threshold ago
        if self.last_cycle_at is not None:
            age = time.time() - self.last_cycle_at
            if age > 2 * self._staleness_threshold:
                return "warn"
        return "ok"

    # ------------------------------------------------------------------
    # Public methods
    # ------------------------------------------------------------------

    def stats_snapshot(self) -> dict[str, Any]:
        """Return delivery counters and errors from one consistent read."""
        with self._lock:
            return {
                "last_cycle_at": self.last_cycle_at,
                "last_sync_at": self.last_sync_at,
                "last_upload_at": self.last_upload_at,
                "last_metrics_count": self.last_metrics_count,
                "last_events_count": self.last_events_count,
                "last_error": self.last_error,
            }

    def _record_upload(self, metrics: int, events: int) -> None:
        """Record a fully acknowledged queued payload, even if its file cleanup fails."""
        with self._lock:
            self.last_sync_at = time.time()
            if metrics or events:
                self.last_upload_at = self.last_sync_at
                self.last_metrics_count = metrics
                self.last_events_count = events

    def run_once(self, providers: list[str] | None = None) -> bool:
        """Run one collection+ingest cycle synchronously. Returns True on success."""
        with self._lock:
            if self._cycle_running:
                logging.debug("run_once: cycle already in progress, skipping")
                return False
            self._cycle_running = True
        try:
            return self._run_once_impl(providers=providers)
        finally:
            # Aliases are needed only until this cycle's watermark advancement.
            # Clear before releasing the guard so another cycle cannot race us.
            _EVENT_WATERMARK_ALIASES.clear()
            with self._lock:
                self._cycle_running = False

    def _run_once_impl(self, providers: list[str] | None = None) -> bool:
        """Inner implementation of run_once (called only when no cycle is running)."""
        cycle_config = dict(self._config)
        from scripts.sidecar_pkg import source_protocol
        from scripts.sidecar_pkg.source_settings import report

        source_protocol.sync(cycle_config, get_sidecar_dir() / "source-control.json", report)
        api_url = cycle_config["api_url"]
        api_key = cycle_config["api_key"]

        try:
            if providers is None:
                logging.info("Starting full collection cycle...")
            elif not providers:
                logging.debug("Heartbeat — pinging server for instructions")
            else:
                logging.info(f"Starting targeted collection for: {providers}...")

            scope_login_dirs(cycle_config)
            collection_result = run_collection(cycle_config, providers=providers)
            metrics = collection_result.metrics
            events = collection_result.events
            session_name_records = collection_result.session_names
            remote_session_records = collection_result.remote_sessions
            collection_errors = collection_result.error_count
            completed_providers = collection_result.completed_providers

            system = platform.system()
            os_platform = f"{system}/{platform.release()}"
            sidecar_version = self._config.get("sidecar_version") or _SIDECAR_VERSION
            # Whether this build can replace its own binary (frozen, non-Docker).
            # From-source / Docker report False so the server won't offer a
            # self-update push. None on any failure → server stays permissive.
            try:
                from scripts.sidecar_pkg.self_update import self_update_supported

                self_update_capable: bool | None = self_update_supported()
            except Exception:
                self_update_capable = None
            try:
                from scripts.sidecar_pkg.asset_names import detect_target

                sidecar_target: str | None = detect_target()
            except Exception:
                sidecar_target = None
            # None (unknown) for a sidecar that never armed keep-alive (the tray app).
            keep_alive = _KEEP_ALIVE.reported()
            keep_alive_providers = _KEEP_ALIVE.reported_providers()
            update_channel, auto_update = _reported_update_settings()

            # Try to flush queue first
            queue_flush(
                api_url,
                api_key,
                stop_event=self._stop_event,
                config=self._config,
                on_upload=self._record_upload,
            )

            # Spec §7.3: cap each POST at 1000 events. Bootstrap (90-day backfill)
            # commonly produces 5k–50k events; a single payload would exceed the
            # server's 8 MB body limit. Send the first batch with metrics +
            # heartbeat fields; subsequent batches are events-only.
            EVENT_BATCH_SIZE = 1000
            batch_count = max(1, (len(events) + EVENT_BATCH_SIZE - 1) // EVENT_BATCH_SIZE)
            event_batches = (
                events[i : i + EVENT_BATCH_SIZE]
                for i in range(0, max(1, len(events)), EVENT_BATCH_SIZE)
            )

            success = True
            events_failed = False
            result: Any = None
            latest_successful_result: Any = None
            requested_poll_providers: list[str] = []
            has_poll_instruction = False
            trigger_requested = False
            update_requested = False
            code: int = 0
            ingest_url = f"{api_url.rstrip('/')}/api/v1/fleet/ingest"
            for batch_idx, event_batch in enumerate(event_batches):
                first_batch = batch_idx == 0
                safari_access = None
                if first_batch and system == "Darwin":
                    from scripts.sidecar_pkg.safari_cookies import probe_access

                    safari_access = {
                        "state": probe_access(persist=False),
                        "checked_at": datetime.datetime.now(datetime.UTC).isoformat(),
                    }
                payload = {
                    "provider": f"sidecar-{get_hostname()}",
                    "metrics": metrics if first_batch else [],
                    "events": event_batch,
                    # First batch only; at most the server's per-request cap.
                    "session_names": session_name_records if first_batch else None,
                    "claude_remote_sessions": remote_session_records if first_batch else None,
                    "sidecar_id": get_hostname(),
                    "sidecar_version": sidecar_version,
                    "os_platform": os_platform,
                    "self_update_capable": self_update_capable if first_batch else None,
                    "sidecar_target": sidecar_target if first_batch else None,
                    "keep_alive": keep_alive if first_batch else None,
                    "keep_alive_providers": keep_alive_providers if first_batch else None,
                    "log_level": _effective_log_level() if first_batch else None,
                    "claude_telemetry_status": _CLAUDE_TELEMETRY_STATUS if first_batch else None,
                    "auto_update": auto_update if first_batch else None,
                    "update_channel": update_channel if first_batch else None,
                    "collection_errors": collection_errors if first_batch else 0,
                    "completed_providers": completed_providers if first_batch else None,
                    "identity_sources": dict(_IDENTITY_REPORT) if first_batch else None,
                    "login_dirs_report": login_directory_report() if first_batch else None,
                    "safari_access": safari_access,
                    "last_log_lines": (_tail_log(20) if not providers else [])
                    if first_batch
                    else [],
                }
                success, result, code = http_post_signed_with_retry(
                    ingest_url,
                    payload,
                    api_key,
                    max_attempts=self._config.get("retry_attempts", 3),
                    backoff_seconds=self._config.get("retry_backoff_seconds", 5),
                    stop_event=self._stop_event,
                    config=self._config,
                )
                if not success:
                    break  # don't keep firing batches if the server is rejecting them
                if (
                    first_batch
                    and isinstance(result, dict)
                    # An older server ignores the field and never answers it.
                    and "names_upserted" in result
                    # A failed upsert answers 200 with ``names_error``: keep
                    # the names unsent so the next cycle retries them
                    # (``names_upserted`` 0 alone is legitimate: unchanged).
                    and not result.get("names_error")
                ):
                    _commit_session_names(session_name_records)
                if collection_result.cowork_batch is not None and not (
                    isinstance(result, dict) and result.get("events_error")
                ):
                    collection_result.cowork_batch.mark_owned(event_batch)
                latest_successful_result = result
                if isinstance(result, dict):
                    trigger_requested = trigger_requested or bool(result.get("trigger"))
                    update_requested = update_requested or bool(result.get("update_now"))
                    poll_providers = result.get("poll_providers")
                    if poll_providers is not None:
                        has_poll_instruction = True
                        for provider in poll_providers:
                            if provider not in requested_poll_providers:
                                requested_poll_providers.append(provider)
                if isinstance(result, dict) and result.get("events_reattributed"):
                    # A retag / hint change moved already-stored events onto
                    # the account this cycle stamped — surfaced for diagnosis.
                    logging.info(
                        f"  server re-attributed {result['events_reattributed']} "
                        "previously stored event(s) to their new account"
                    )
                if isinstance(result, dict) and result.get("events_error"):
                    # HTTP 200 but the server failed to store this batch's
                    # events — keep the watermark so they are re-extracted
                    # next cycle instead of being lost.
                    events_failed = True
                if batch_count > 1:
                    logging.info(
                        f"  sent batch {batch_idx + 1}/{batch_count} ({len(event_batch)} events)"
                    )

            if not success:
                _discard_session_names()
            if not success or events_failed:
                # Unlike transcript events, telemetry events cannot be
                # re-extracted next cycle.
                try:
                    from scripts.sidecar_pkg.otel_receiver import get_receiver

                    get_receiver().requeue(events)
                except Exception:
                    logging.debug("Telemetry events not requeued", exc_info=True)

            with self._lock:
                self.last_cycle_at = time.time()
                self.last_http_code = code
                if success:
                    self.last_sync_at = self.last_cycle_at
                    if not events_failed and (metrics or events):
                        self.last_upload_at = self.last_cycle_at
                        self.last_metrics_count = len(metrics)
                        self.last_events_count = len(events)

            # The MiniMax Code extractor keeps an id-based cursor of its own:
            # the runtime's ``ts`` is not globally monotonic, so the shared
            # timestamp watermark cannot bound its scan without dropping
            # rows. The cursor moves only once the server has confirmed the
            # ingest, so a failed push re-sends the same rows instead of
            # skipping them — the parked advance is dropped whenever the push
            # did not land, so the next cycle re-extracts them.
            try:
                from scripts.sidecar_pkg.event_extractors.minimax_code import (
                    commit_pending_state,
                    discard_pending_state,
                )

                minimax_pushed = any(ev.get("provider_id") == "minimax" for ev in events)
                if minimax_pushed and success and not events_failed:
                    commit_pending_state()
                else:
                    discard_pending_state()
            except Exception as e:
                logging.warning(f"Failed to advance the MiniMax Code cursor: {e}")

            if success:
                if (metrics or events) and not events_failed:
                    logging.info(f"Successfully sent {len(metrics)} metrics, {len(events)} events")
                else:
                    logging.debug("Heartbeat successful")

                # Advance watermark for successfully pushed events.
                if events and events_failed:
                    logging.warning(
                        "Server reported an event-ingest failure; keeping the event "
                        "watermark so the events are re-sent next cycle"
                    )
                if not events_failed:
                    try:
                        from scripts.sidecar_pkg.event_watermark import EventWatermark
                        from scripts.sidecar_pkg.otel_receiver import (
                            EVENT_ID_PREFIX as OTEL_EVENT_ID_PREFIX,
                        )

                        wm = collection_result.watermark or EventWatermark(
                            Path(
                                os.path.expanduser("~/.config/runway-sidecar/event-watermark.json")
                            )
                        )
                        for ev in events:
                            # Telemetry events arrive out of band: moving the
                            # transcript watermark past them would skip
                            # transcript events not yet written.
                            if str(ev.get("event_id", "")).startswith(OTEL_EVENT_ID_PREFIX):
                                continue
                            ts_str = ev.get("ts")
                            if ts_str:
                                try:
                                    ts = datetime.datetime.fromisoformat(
                                        ts_str.replace("Z", "+00:00")
                                    )
                                    wm.advance(
                                        ev["provider_id"], ev["account_id"], ts, persist=False
                                    )
                                    alias = _EVENT_WATERMARK_ALIASES.get(
                                        (ev["provider_id"], ev.get("event_id", ""))
                                    )
                                    if alias is not None:
                                        wm.advance(alias[0], alias[1], ts, persist=False)
                                except Exception:
                                    logging.debug(
                                        "Failed to advance event watermark", exc_info=True
                                    )
                        wm.commit()
                    except Exception as e:
                        logging.warning(f"Failed to advance event watermark: {e}")

                with self._lock:
                    self.last_error = (
                        "Server failed to store usage events; retry pending."
                        if events_failed
                        else None
                    )
                    self._status_reason = "error" if events_failed else "success"
                self._fire_status_change()

                self._apply_ingest_instructions(
                    latest_successful_result,
                    requested_poll_providers,
                    has_poll_instruction,
                    trigger_requested,
                    update_requested,
                    request_target=(api_url, api_key),
                )

                return True

            # Check for clock skew error (400 timestamp_expired). Note that
            # `result["detail"]` is a dict only for the structured clock-skew
            # response — validation errors return a plain string there.
            detail = result.get("detail") if isinstance(result, dict) else None
            if (
                code == 400
                and isinstance(detail, dict)
                and detail.get("error") == "timestamp_expired"
            ):
                skew = detail.get("skew_seconds", "?")
                logging.error("=" * 60)
                logging.error("⚠️  CLOCK SKEW DETECTED — REQUEST REJECTED")
                logging.error(f"Server reported skew of {skew} seconds.")
                logging.error("Please check NTP sync on this machine.")
                logging.error("=" * 60)
            else:
                logging.error(f"Failed to send metrics (HTTP {code}): {result}")

            # A code-0 failure (no HTTP response at all) combined with a missing
            # extraction dir means the *local* frozen runtime is corrupted, not
            # that the server is unreachable — retrying forever can never fix
            # that. Exit hard so systemd's Restart=always re-extracts a clean
            # runtime. Runs on a background daemon thread, so sys.exit() alone
            # would only unwind this thread; os._exit() terminates the process.
            if code == 0 and _frozen_runtime_missing():
                logging.critical(
                    "Frozen runtime extraction dir is gone (%s) — exiting so "
                    "the service supervisor can restart with a clean unpack.",
                    getattr(sys, "_MEIPASS", "?"),
                )
                os._exit(70)  # EX_SOFTWARE

            # Only queue metrics payloads; heartbeats don't need to be queued
            queue_saved = True
            queueable = strip_credentials(payload)
            # Replayed usage must not replace a live Safari access report.
            queueable.pop("safari_access", None)
            if queueable.get("metrics") or events:
                queue_saved = queue_push(queueable, self._config.get("queue_max_size_mb"))
                if queue_saved and collection_result.cowork_batch is not None:
                    collection_result.cowork_batch.mark_owned(queueable.get("events", []))

            with self._lock:
                self.last_error = str(result)
                # "error" if we got a real HTTP response (non-2xx), "queued" for
                # network-level failures (no connectivity, code 0) with a durable
                # queue entry.
                self._status_reason = "error" if code > 0 or not queue_saved else "queued"
                if not queue_saved:
                    self.last_error = "Offline queue is full; payload was not saved for retry."
            self._fire_status_change()
            # Earlier successful batches may have consumed one-shot server instructions.
            self._apply_ingest_instructions(
                latest_successful_result,
                requested_poll_providers,
                has_poll_instruction,
                trigger_requested,
                update_requested,
                request_target=(api_url, api_key),
            )
            return False

        except Exception as e:
            logging.error(f"Unexpected error in collection loop: {e}")
            with self._lock:
                self.last_cycle_at = time.time()
                self.last_error = str(e)
                self._status_reason = "error"
            self._fire_status_change()
            return False

    def start(self) -> None:
        """Spawn a background daemon thread running the collection loop."""
        from scripts.sidecar_pkg.keychain_client import reopen_keychain_client

        reopen_keychain_client()
        from scripts.sidecar_pkg.otel_receiver import start_receiver

        start_receiver()  # a taken port costs one warning, never the sidecar
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._loop, name="DaemonRunner", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """Signal the loop to exit and join the background thread."""
        self._stop_event.set()
        from scripts.sidecar_pkg.otel_receiver import stop_receiver

        stop_receiver()
        from scripts.sidecar_pkg.keychain_client import close_keychain_client

        close_keychain_client()
        if self._thread is not None:
            self._thread.join(timeout=30)
            if self._thread.is_alive():
                logging.warning("DaemonRunner thread did not exit within 30s")
            self._thread = None

    def pause(self) -> None:
        """Temporarily skip collection cycles."""
        with self._lock:
            self._paused = True
            self._status_reason = "paused"
        self._fire_status_change()

    def resume(self) -> None:
        """Unpause collection cycles."""
        with self._lock:
            self._paused = False
            # Restore status based on last cycle result; treat as starting if no cycle yet
            if self.last_cycle_at is None:
                self._status_reason = "starting"
            else:
                # Restore to "success" so the status property can recompute ok/warn from
                # last_cycle_at staleness rather than remaining stuck on "paused"
                self._status_reason = "success"
        self._fire_status_change()

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _fire_status_change(self) -> None:
        """Invoke on_status_change callback if provided."""
        if self.on_status_change is not None:
            self.on_status_change(self.status)

    def _apply_ingest_instructions(
        self,
        result: Any,
        poll_providers: list[str],
        has_poll_instruction: bool,
        trigger_requested: bool,
        update_requested: bool,
        *,
        request_target: tuple[str, str] | None = None,
    ) -> None:
        """Apply settings from the latest successful response and merged instructions."""
        if request_target is not None and request_target != (
            self._config.get("api_url", ""),
            self._config.get("api_key", ""),
        ):
            return  # an in-flight response from the previous pairing is no longer authoritative
        if isinstance(result, dict):
            recheck_updates = False
            if "login_dirs" in result:
                apply_remote_login_dirs(result["login_dirs"], request_target)
            if "log_level" in result:
                _apply_server_log_level(result.get("log_level"))
            if "claude_telemetry" in result:
                global _CLAUDE_TELEMETRY_SERVER
                _CLAUDE_TELEMETRY_SERVER = bool(result.get("claude_telemetry", False))
                _sync_claude_telemetry()
            # Replace identities because the server withdraws hints by omission.
            if "identities" in result:
                global _ACCOUNT_IDENTITIES
                _ACCOUNT_IDENTITIES = dict(result.get("identities") or {})
                logging.debug(f"Server provided identities: {_ACCOUNT_IDENTITIES}")

            reset_anchors = result.get("reset_anchors")
            if reset_anchors:
                global _GLOBAL_RESET_ANCHORS
                _GLOBAL_RESET_ANCHORS.update(reset_anchors)
                logging.debug(f"Server reset_anchors: {reset_anchors}")

            update_channel = result.get("sidecar_update_channel")
            if update_channel:
                global _UPDATE_CHANNEL
                if update_channel != _UPDATE_CHANNEL:
                    logging.debug(f"Server update channel: {update_channel}")
                    recheck_updates = True
                _UPDATE_CHANNEL = update_channel

            if "keep_alive_desired" in result:
                _KEEP_ALIVE.set_remote(result.get("keep_alive_desired"))
            if "keep_alive_desired_providers" in result:
                _KEEP_ALIVE.set_remote_providers(result.get("keep_alive_desired_providers"))
            if "keep_alive_fleet_default" in result:
                _KEEP_ALIVE.set_fleet_default(result.get("keep_alive_fleet_default"))

            global _AUTO_UPDATE_SERVER
            server_auto = bool(result.get("sidecar_auto_update", False))
            if server_auto != _AUTO_UPDATE_SERVER:
                logging.debug(f"Server auto-update flag: {server_auto}")
                recheck_updates = True
            _AUTO_UPDATE_SERVER = server_auto
            # Absent from older servers, which don't say whether it is an override.
            global _AUTO_UPDATE_SERVER_SOURCE
            _AUTO_UPDATE_SERVER_SOURCE = (
                "sidecar override"
                if result.get("sidecar_auto_update_source") == "sidecar override"
                else "fleet"
            )
            if recheck_updates and _UPDATE_RECHECK is not None:
                try:
                    _UPDATE_RECHECK()
                except Exception:
                    logging.debug("Update re-check trigger failed", exc_info=True)

        if update_requested:
            logging.info("Server pushed an update; installing now")
            try:
                from scripts.sidecar_pkg.self_update import self_update

                self_update(
                    _SIDECAR_VERSION,
                    os.environ.get("RUNWAY_UPDATE_CHANNEL") or _UPDATE_CHANNEL,
                )
            except Exception:
                logging.warning("Pushed self-update failed", exc_info=True)

        if trigger_requested:
            logging.info("Remote trigger received — collecting everything on next heartbeat")
            self._next_poll_providers = None
            self._trigger_event.set()
        elif has_poll_instruction:
            self._next_poll_providers = poll_providers
            if poll_providers:
                logging.info(f"Server requested targeted poll: {poll_providers}")

    def _interruptible_sleep(self, seconds: float) -> None:
        """Sleep for up to *seconds*, but wake immediately on stop or trigger."""
        deadline = time.time() + seconds
        while not self._stop_event.is_set() and not self._trigger_event.is_set():
            remaining = deadline - time.time()
            if remaining <= 0:
                break
            self._stop_event.wait(timeout=min(remaining, 1.0))
        self._trigger_event.clear()

    def _loop(self) -> None:
        """Background thread: heartbeat the server until stopped.

        Each iteration is short (default 60s). What runs on each heartbeat
        is decided by the server's previous /fleet/ingest response:
          * None  → cold-start full collection
          * []    → heartbeat only (push empty payload, get instructions back)
          * [p1…] → collect just those providers (per-provider cadence due)
          * trigger=true also resets to None and wakes the sleep early.
        """
        while not self._stop_event.is_set():
            if self._paused:
                # While paused, sleep in short bursts so stop() is responsive
                self._stop_event.wait(timeout=1)
                continue

            with self._lock:
                providers = self._next_poll_providers

            self.run_once(providers=providers)

            if self._stop_event.is_set():
                break

            # Short heartbeat sleep — wakes early on stop or remote trigger.
            self._interruptible_sleep(self._heartbeat)

        logging.info("DaemonRunner loop exited.")


def _cli_pair(values: list[str], config_path: str | None) -> int:
    """``--pair``: redeem a one-time code and write api_url/api_key. Exit code."""
    from scripts.sidecar_pkg import pairing
    from scripts.sidecar_pkg.identity import normalize_sidecar_id

    path = Path(config_path) if config_path else get_sidecar_dir() / "config.json"
    # Best-effort read of just the two TLS keys from any existing config —
    # NOT load_config(), which creates a template and exits(1) when the file
    # doesn't exist yet, the common case for a first-time --pair. A sidecar
    # re-pairing against a self-signed or otherwise custom-CA server needs
    # these honoured on the redeem call itself, same as every other request
    # this sidecar makes.
    tls_config: dict[str, Any] | None = None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            tls_config = {k: raw[k] for k in ("ca_bundle", "tls_insecure") if k in raw}
    except (OSError, ValueError) as exc:
        logging.debug("Pairing TLS config unavailable from %s: %s", path, exc)

    try:
        if len(values) == 1 and pairing.is_pair_url(values[0]):
            target = pairing.parse_pair_url(values[0])
        elif len(values) == 2:
            target = pairing.PairTarget(
                server=pairing.normalize_server(values[0]),
                code=pairing.normalize_code(values[1]),
            )
        else:
            print("usage: --pair 'runway-sidecar://pair?…'  |  --pair SERVER_URL CODE")
            return 2
        # The CLI invocation itself is the explicit confirmation, but still say
        # out loud where this machine's data will go.
        print(f"Pairing with {target.server} …")
        creds = pairing.redeem(
            target, hostname=normalize_sidecar_id(socket.gethostname()), config=tls_config
        )
    except pairing.PairingError as exc:
        print(f"Pairing failed: {exc}")
        return 1
    ensure_dirs()
    pairing.write_config(
        path,
        creds["api_url"],
        creds["api_key"],
        device={key: value for key, value in creds.items() if key.startswith("device_")},
    )
    print(f"Paired. Wrote api_url={creds['api_url']} and the ingest key to {path}")
    print("Restart the sidecar (or its service) to start reporting.")
    return 0


def main():
    from app.core.console import force_utf8_console
    from scripts.sidecar_pkg.minimax_code_probe import probe_command
    from scripts.sidecar_pkg.signatures import verification_command

    # Before anything writes to the console: a redirected stdout/stderr uses
    # the locale code page on Windows, which cannot encode the glyphs and emoji
    # some log lines carry.
    force_utf8_console()

    verification_command(sys.argv[1:])
    # A read-only report of what the sidecar can read from the MiniMax Code
    # runtime store on this host.
    probe_command(sys.argv[1:])
    # Before anything can spawn a subprocess: the self-update hand-off variable must not leak
    # into children, and the abandoned runtime dir is dead weight.
    from scripts.sidecar_pkg.runtime_cleanup import release_retired_runtime

    release_retired_runtime()

    parser = argparse.ArgumentParser(description="Runway Sidecar")
    parser.add_argument("--config", help="Path to config.json")
    parser.add_argument("--run-once", action="store_true", help="Run once and exit")
    parser.add_argument("--daemon", action="store_true", help="Run as daemon (default)")
    parser.add_argument(
        "--self-update",
        "--update",
        dest="self_update",
        action="store_true",
        help="Download, verify and install the latest build, then exit",
    )
    parser.add_argument(
        "--pair",
        nargs="+",
        metavar="LINK_OR_SERVER",
        help=(
            "Pair with a Runway server using a one-time code from the dashboard "
            "(Fleet → Add sidecar → Pair): either the runway-sidecar://pair?… link, "
            "or SERVER_URL CODE. Writes api_url/api_key to the config, then exits."
        ),
    )
    parser.add_argument(
        "--rollback",
        action="store_true",
        help="Swap the build kept by the last self-update back in, then exit",
    )
    parser.add_argument(
        "--keep-alive",
        action="store_true",
        help=(
            "Daemon mode: renew the Antigravity (agy) access token with "
            "`agy models` whenever it lapses, and refresh the xAI (Grok), Claude Code, "
            "Codex (ChatGPT) and MiniMax Code logins in their CLIs' own credential files "
            "before they expire (opt-in; config "
            '"keep_alive": true is the same on/off switch for all renewers; it can also be '
            "toggled per sidecar from the Fleet page)"
        ),
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {_SIDECAR_VERSION}",
    )
    args = parser.parse_args()

    if args.pair:
        # Before load_config(): a fresh machine has no usable config yet, and
        # pairing is exactly what creates one.
        sys.exit(_cli_pair(args.pair, args.config))

    config = load_config(args.config)
    setup_logging(config.get("log_level", "INFO"), config.get("log_file_enabled", True))

    # Manual self-update runs one synchronous download→verify→install and exits.
    # Handled before write_pid_file() so a running daemon's PID lock can't block
    # an explicit `--self-update` invocation.
    if args.self_update:
        from scripts.sidecar_pkg.self_update import self_update

        channel = os.environ.get("RUNWAY_UPDATE_CHANNEL") or _UPDATE_CHANNEL
        ok = self_update(_SIDECAR_VERSION, channel, restart=False)
        sys.exit(0 if ok else 1)
    if args.rollback:
        from scripts.sidecar_pkg.self_update import rollback

        sys.exit(0 if rollback(_SIDECAR_VERSION, restart=False) else 1)

    # Tri-state local override: explicit true/false wins over the server flag;
    # absent (None) defers to the server's fleet-wide setting.
    configure_login_dirs(config)
    global _AUTO_UPDATE_LOCAL, _CLAUDE_TELEMETRY_LOCAL
    local_auto = config.get("auto_update")
    _AUTO_UPDATE_LOCAL = None if local_auto is None else bool(local_auto)
    local_telemetry = config.get("claude_telemetry")
    _CLAUDE_TELEMETRY_LOCAL = None if local_telemetry is None else bool(local_telemetry)
    _sync_claude_telemetry()

    if not write_pid_file():
        sys.exit(1)
    from scripts.sidecar_pkg.self_update import reclaim_stale_state

    reclaim_stale_state()
    # A self-update re-execs without running atexit; free the PID file first so the new
    # image does not mistake it for a second running sidecar.
    from scripts.sidecar_pkg.self_update import register_pre_exec_hook

    register_pre_exec_hook(remove_pid_file, on_failure=write_pid_file)

    setup_signal_handlers()
    atexit.register(cleanup)

    api_url = config["api_url"]

    logging.info(f"Sidecar started for {api_url}")

    global _daemon_running
    _daemon_running = True

    runner = DaemonRunner(config)

    if args.run_once:
        runner.run_once()
    else:
        runner.start()

        # Background update check. Logs a warning when a newer build is
        # available on the active channel; when `auto_update` is on (frozen
        # builds only), it also self-installs. Channel priority:
        # RUNWAY_UPDATE_CHANNEL env override > server-synced > inferred.
        update_thread = None
        try:
            from scripts.sidecar_pkg.update_check import UpdateCheckThread

            def _channel_getter() -> str | None:
                return os.environ.get("RUNWAY_UPDATE_CHANNEL") or _UPDATE_CHANNEL

            def _maybe_self_update(_desc: str) -> None:
                skipped = _auto_update_skip_reason()
                if skipped:
                    logging.info(f"{skipped}; not installing {_desc}")
                    return
                from scripts.sidecar_pkg.self_update import self_update

                self_update(_SIDECAR_VERSION, _channel_getter())

            update_thread = UpdateCheckThread(
                _SIDECAR_VERSION,
                channel_getter=_channel_getter,
                on_update_available=_maybe_self_update,
                auto_update_getter=logged_auto_update_decision,
            )
            # Bind the re-check hook before the thread starts, so a check-in that lands
            # right away can never find it unset and leave the next check a day out.
            global _UPDATE_RECHECK
            _UPDATE_RECHECK = update_thread.poke
            update_thread.start()
        except Exception:
            logging.debug("Update-check thread not started", exc_info=True)

        # Optional keep-alive (login renewal; see KEEP_ALIVE_LABELS in refresh_policy). Off by default — opt in with
        # --keep-alive (or config "keep_alive": true), or per sidecar from the dashboard
        # (the server's `keep_alive_desired` on each ingest response overrides the local flag).
        _KEEP_ALIVE.arm(bool(args.keep_alive or config.get("keep_alive") is True))

        try:
            # Block until signal handler sets _daemon_running = False
            while _daemon_running:
                time.sleep(1)
        finally:
            if update_thread is not None:
                update_thread.stop()
            _KEEP_ALIVE.stop()
            runner.stop()

    logging.info("Sidecar stopping...")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--authorize-keychain-source"]:
        from scripts.sidecar_pkg.source_setup import authorization_command

        authorization_command(sys.argv[1:])
    elif sys.argv[1:2] == ["--authorize-claude-keychain"]:
        from scripts.sidecar_pkg.keychain_authorization import authorization_command

        authorization_command(sys.argv[1:])
    elif sys.argv[1:] == ["--runway-keychain-worker"]:
        from scripts.sidecar_pkg.keychain_worker import worker_main

        worker_main()
    else:
        main()
