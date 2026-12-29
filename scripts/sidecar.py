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

import datetime as _datetime
import json
import logging
import os
import platform  # noqa: F401 — facade attribute read by moved modules and tests
import re
import subprocess
import sys
import threading
import time  # noqa: F401 — facade attribute patched by tests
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
from scripts.sidecar_pkg import daemon as _daemon
from scripts.sidecar_pkg import generic_collector as _generic_collector
from scripts.sidecar_pkg import local_paths, registry_baked
from scripts.sidecar_pkg import opencode_credentials as _opencode_credentials
from scripts.sidecar_pkg import pid_http as _pid_http
from scripts.sidecar_pkg import provider_events as _provider_events
from scripts.sidecar_pkg.local_paths import (
    get_sidecar_dir,  # noqa: F401 — facade attribute patched by tests
    local_keychain_login_dirs,
)

# Module attribute kept for tests and callers that read sidecar.datetime.
datetime = _datetime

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
get_queue_dir = _config_logging.get_queue_dir
get_log_path = _config_logging.get_log_path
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
get_platform_config_dir = _config_logging.get_platform_config_dir
resolve_path = _config_logging.resolve_path


# Re-exported names moved to sidecar_pkg.pid_http. Assignments keep
# sidecar.<name> importable and patchable by existing tests and callers.
_pid_is_alive = _pid_http._pid_is_alive
_process_start_token = _pid_http._process_start_token
write_pid_file = _pid_http.write_pid_file
remove_pid_file = _pid_http.remove_pid_file
cleanup = _pid_http.cleanup
setup_signal_handlers = _pid_http.setup_signal_handlers
_open_directory = _pid_http._open_directory
build_ssl_context = _pid_http.build_ssl_context
health_check = _pid_http.health_check
http_post_signed = _pid_http.http_post_signed
http_post_signed_with_retry = _pid_http.http_post_signed_with_retry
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
_collect_opencode_session_names = _account_discovery._collect_opencode_session_names
_collect_minimax_code_session_names = _account_discovery._collect_minimax_code_session_names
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

# Re-exported names moved to sidecar_pkg.daemon. Assignments keep
# sidecar.<name> importable and patchable by existing tests and callers.
DaemonRunner = _daemon.DaemonRunner
_cli_pair = _daemon._cli_pair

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

# Public facade surface: tests, callers and sidecar_pkg reach these names as
# ``sidecar.<name>`` or ``_sidecar_attr("<name>")``. Listing them marks them as
# intentional (they are otherwise unused inside this module).
__all__ = [
    "BrowserCookieExtractor",
    "CollectionResult",
    "DaemonRunner",
    "GenericCollector",
    "SOURCE_BLOCK_REASONS",
    "_ACCOUNT_IDENTITIES",
    "_AG_PRE_EXPIRY_WARNING_SECONDS",
    "_BASE_LOG_LEVEL",
    "_BlockedCookieStore",
    "_CANONICAL_MAP_LOADERS",
    "_CREDENTIAL_CACHE",
    "_CREDENTIAL_DISCOVERY_STATE",
    "_EVENT_IDENTITY_PROVIDER",
    "_EVENT_PROVIDERS",
    "_EVENT_WATERMARK_ALIASES",
    "_FINGERPRINT_KEY_FIELDS",
    "_GLOBAL_RESET_ANCHORS",
    "_IDENTITY_REPORT",
    "_KEEP_ALIVE",
    "_KEYLESS_FILES_LOGGED",
    "_LEGACY_EVENT_ACCOUNT_DISCOVERY",
    "_LOG_LEVEL_SERVER",
    "_MAX_HINT_PROVIDERS",
    "_MINIMAX_CODE_STORES_READ",
    "_PASS_THROUGH_EVENT_PROVIDERS",
    "_PASS_THROUGH_PROVIDER_PREFIX",
    "_RedactingFilter",
    "_SERVER_IDENTITY_PROVIDERS",
    "_SESSION_NAME_COLLECTORS",
    "_SIDECAR_VERSION",
    "_STABLE_SUBJECT_FIELDS",
    "_TOKEN_ONLY_UNITS",
    "_UPDATE_RECHECK",
    "__REGISTRY__",
    "__extract_provider_id",
    "_ag_account_email",
    "_apply_resolved_hints",
    "_apply_server_log_level",
    "_build_canonical_hints_for_provider",
    "_check_queue_snapshot",
    "_claude_login_paths",
    "_cli_pair",
    "_codex_account_email",
    "_codex_login_paths",
    "_collect_minimax_code_session_names",
    "_collect_opencode_session_names",
    "_collect_session_names_for_provider",
    "_commit_session_names",
    "_cookie_store_advice",
    "_cookie_store_blocked",
    "_cookie_store_detail",
    "_cookie_store_reason",
    "_cookie_store_remedy",
    "_credential_health_observations",
    "_daemon_running",
    "_decode_id_token_email",
    "_discard_session_names",
    "_discover_anthropic_log_paths",
    "_discover_antigravity_db_paths",
    "_discover_codex_log_paths",
    "_discover_gemini_log_paths",
    "_discover_grok_updates_paths",
    "_discover_hermes_db_paths",
    "_discover_minimax_code_db_paths",
    "_discover_opencode_db_path",
    "_effective_log_level",
    "_expiry_seconds",
    "_extract_directory_events",
    "_extract_events_for_provider",
    "_file_rule_paths_with_opencode_v2",
    "_frozen_runtime_missing",
    "_gemini_account_email",
    "_get_credential_cache",
    "_grok_account_identity",
    "_grok_auth_scope_entry",
    "_hermes_account_identity",
    "_hostname",
    "_is_expiry_key",
    "_is_pass_through_provider",
    "_key_glob",
    "_log_keyless_file_once",
    "_make_account_extractor",
    "_make_account_extractor_antigravity",
    "_make_account_extractor_hermes",
    "_make_account_extractor_minimax_code",
    "_make_account_extractor_opencode",
    "_minimax_code_account_identity",
    "_minimax_code_login_paths",
    "_open_directory",
    "_open_queue_file",
    "_opencode_account_email",
    "_opencode_account_json_paths",
    "_opencode_local_key_binding",
    "_pid_is_alive",
    "_post_credential_manifest",
    "_process_start_token",
    "_queue_limit_mb",
    "_queue_names",
    "_record_cookie_store_block",
    "_record_expiry",
    "_replay_queue_lines",
    "_reset_minimax_cursor_state",
    "_sanitize_queue_line",
    "_secure_queue_dir",
    "_session_cookie_env_var",
    "_strip_jsonc",
    "_subprocess_creationflags",
    "_tail_log",
    "_unlink_queue_file",
    "_windows_cred_cache",
    "_windows_cred_ttl_seconds",
    "blocked_source_entries",
    "build_ssl_context",
    "cleanup",
    "credential_origin_for_provider",
    "custom_login_dirs",
    "datetime",
    "decrypt_chromium_cookie",
    "discover_anthropic_email",
    "discover_anthropic_oauth_email",
    "ensure_dirs",
    "expand_file_rule_paths",
    "expiry_seconds",
    "fingerprinted_credential_origin",
    "get_hostname",
    "get_log_path",
    "get_pid_file_path",
    "get_platform_config_dir",
    "get_queue_dir",
    "get_sidecar_dir",
    "get_windows_credential",
    "has_unexpired_token",
    "health_check",
    "http_post_signed",
    "http_post_signed_with_retry",
    "load_config",
    "parse_simple_yaml",
    "platform",
    "queue_flush",
    "queue_push",
    "queue_rotate",
    "read_kimi_cli_device_id",
    "redact_log_text",
    "remove_pid_file",
    "report_cookie_stores",
    "reset_cookie_store_tracking",
    "resolve_path",
    "resolve_paths",
    "run_collection",
    "setup_logging",
    "setup_signal_handlers",
    "strip_credentials",
    "time",
    "v2_db_for_auth",
    "write_pid_file",
]


def main():
    from app.core.console import force_utf8_console

    force_utf8_console()
    return _daemon.main()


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
