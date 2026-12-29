"""Account identity, login-path and session-name discovery for the sidecar.

Split out of ``scripts/sidecar.py``. Helpers and mutable state still owned by
``sidecar`` (custom login dirs, registry, log paths, cached credentials and the
other module globals tests patch) are read back from that module at call time,
so a ``monkeypatch.setattr(sidecar, ...)`` still intercepts the moved code.
This module must not import ``scripts.sidecar`` at import time (circular
import); the facade-based helpers require ``sidecar`` to be loaded.
"""

from __future__ import annotations

import json
import logging
import os
import platform
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from scripts.sidecar_pkg.offline_queue import _facade, _sidecar_attr

# Names other modules read.
__all__ = [
    "_ACCOUNT_IDENTITIES",
    "_AG_PRE_EXPIRY_WARNING_SECONDS",
    "_CREDENTIAL_CACHE",
    "_CREDENTIAL_DISCOVERY_STATE",
    "_EVENT_IDENTITY_PROVIDER",
    "_EVENT_PROVIDERS",
    "_EVENT_WATERMARK_ALIASES",
    "_GLOBAL_RESET_ANCHORS",
    "_IDENTITY_REPORT",
    "_LEGACY_EVENT_ACCOUNT_DISCOVERY",
    "_MINIMAX_CODE_STORES_READ",
    "_PASS_THROUGH_EVENT_PROVIDERS",
    "_PASS_THROUGH_PROVIDER_PREFIX",
    "_SESSION_NAME_COLLECTORS",
    "_ag_account_email",
    "_claude_login_paths",
    "_codex_account_email",
    "_codex_login_paths",
    "_collect_minimax_code_session_names",
    "_collect_opencode_session_names",
    "_collect_session_names_for_provider",
    "_decode_id_token_email",
    "_discover_antigravity_db_paths",
    "_gemini_account_email",
    "_get_credential_cache",
    "_is_pass_through_provider",
    "_minimax_code_login_paths",
    "discover_anthropic_email",
    "discover_anthropic_oauth_email",
    "get_windows_credential",
]


def _claude_login_paths() -> list[Path]:
    """Every Claude Code credentials file the sidecar pushes, evaluated on each keep-alive tick.

    The same paths as the Claude file rule (``~/.claude``, the platform config dir and every
    ``CLAUDE_CONFIG_DIR`` / ``claude_config_dirs`` entry), so the renewer keeps exactly the logins
    the server is shown. A callable, because the login dirs change on a config reload.
    """
    rules = _sidecar_attr("__REGISTRY__")["providers"].get("anthropic", {}).get("rules", [])
    paths = [p for rule in rules if rule.get("type") == "file" for p in rule.get("paths", [])]
    return _sidecar_attr("expand_file_rule_paths")(paths)


def _codex_login_paths() -> list[Path]:
    """Every Codex ``auth.json`` the sidecar pushes, evaluated on each keep-alive tick.

    The same paths as the ChatGPT file rule (``~/.codex``, the platform config dir and every
    ``CODEX_HOME`` / ``codex_home`` entry). A callable, because the login dirs change on reload.
    """
    rules = _sidecar_attr("__REGISTRY__")["providers"].get("chatgpt", {}).get("rules", [])
    paths = [p for rule in rules if rule.get("type") == "file" for p in rule.get("paths", [])]
    return _sidecar_attr("expand_file_rule_paths")(paths)


def _minimax_code_login_paths() -> list[Path]:
    """Every MiniMax Code ``auth.json`` the sidecar pushes, evaluated on each keep-alive tick.

    The MiniMax provider's file rules also cover OpenCode's ``auth.json`` (a static coding-plan
    key), which is not a login this renewer can renew -- only the app's own store
    (``~/.minimax/auth/*/*/mcode-public/auth.json``) is. The directory name comes from the
    renewer itself, so a rename there cannot silently leave the discovery empty. A callable,
    because the login dirs change on reload.
    """
    from scripts.sidecar_pkg.minimax_code_renewer import CLIENT_DIR

    rules = _sidecar_attr("__REGISTRY__")["providers"].get("minimax", {}).get("rules", [])
    paths = [
        p
        for rule in rules
        if rule.get("type") == "file"
        for p in rule.get("paths", [])
        if CLIENT_DIR in p
    ]
    return _sidecar_attr("expand_file_rule_paths")(paths)


def get_windows_credential(target: str) -> str | None:
    """Extract credential from Windows Credential Manager with caching.

    Read natively through ``advapi32!CredReadW``. The earlier route shelled
    out to PowerShell's ``Get-StoredCredential``, which needs the
    CredentialManager PowerShell module: that module is absent from a stock
    Windows install, so every lookup silently returned nothing and the rule
    was dead on the one platform it was written for. Reading the entry
    directly also spawns no process, so the packaged windowed sidecar cannot
    flash a console.
    """
    if platform.system() != "Windows":
        return None

    now = time.time()
    for cached_target, (password, ttl) in _sidecar_attr("_windows_cred_cache").items():
        if now < ttl and cached_target == target:
            return password

    from scripts.sidecar_pkg.wincred import read_credential_text

    password = read_credential_text(target)
    if password:
        _sidecar_attr("_windows_cred_cache")[target] = (
            password,
            time.time() + _sidecar_attr("_windows_cred_ttl_seconds"),
        )
        return password
    return None


# --- Anthropic JSONL Enrichment ---


def discover_anthropic_email() -> str:
    """Attempt to discover account email from credentials file."""
    custom = [
        str(d / name)
        for d in _sidecar_attr("custom_login_dirs")("CLAUDE_CONFIG_DIR")
        for name in (".credentials.json", ".claude.json")
    ]
    for creds_path in [
        *custom,
        os.path.expanduser("~/.claude/.credentials.json"),
        os.path.expanduser("~/.config/claude/.credentials.json"),
        os.path.expanduser("~/.claude.json"),
    ]:
        if os.path.exists(creds_path):
            try:
                with open(creds_path) as f:
                    data = json.load(f)
                oauth_acc = data.get("oauthAccount", {})
                email = oauth_acc.get("emailAddress", "") or oauth_acc.get("email", "")
                if email:
                    return email
            except Exception:
                logging.debug("Failed to read Anthropic email from %s", creds_path, exc_info=True)
    return ""


def discover_anthropic_oauth_email(credentials_path: Path) -> str:
    """Read the account paired with Claude Code's credentials file.

    Claude Code keeps ``claudeAiOauth`` in ``~/.claude/.credentials.json`` and
    ``oauthAccount`` in ``~/.claude.json``; under ``CLAUDE_CONFIG_DIR=<dir>``
    both move into ``<dir>`` (``<dir>/.credentials.json`` + ``<dir>/.claude.json``).
    Other credential files may belong to a different login, so only pair a file
    with the metadata that sits with it in one of those layouts.
    """
    resolved = credentials_path.resolve()
    metadata_path: Path | None = None
    if resolved == Path(os.path.expanduser("~/.claude/.credentials.json")).resolve():
        metadata_path = Path(os.path.expanduser("~/.claude.json"))
    else:
        for d in _sidecar_attr("custom_login_dirs")("CLAUDE_CONFIG_DIR"):
            if resolved == (d / ".credentials.json").resolve():
                metadata_path = d / ".claude.json"
                break
    if metadata_path is None:
        return ""
    try:
        with metadata_path.open(encoding="utf-8") as file:
            account = json.load(file).get("oauthAccount", {})
        email = account.get("emailAddress") or account.get("email")
        return email if isinstance(email, str) and "@" in email else ""
    except (OSError, ValueError, AttributeError):
        return ""


# --- Account Email Helpers (JWT id_token extraction) ---


def _decode_id_token_email(id_token: str) -> str | None:
    """Extract email from a JWT id_token without verifying the signature."""
    try:
        import base64 as _base64

        payload_b64 = id_token.split(".")[1]
        payload_b64 += "=" * (4 - len(payload_b64) % 4)
        payload = json.loads(_base64.urlsafe_b64decode(payload_b64))
        email = payload.get("email")
        if not (isinstance(email, str) and "@" in email):
            # OpenAI access tokens carry the email in a custom profile claim instead.
            # Known from the token format, not from a captured token in this repo: if it is
            # absent the result is None, i.e. the credential stays pending as before.
            profile = payload.get("https://api.openai.com/profile")
            email = profile.get("email") if isinstance(profile, dict) else None
        return email if isinstance(email, str) and "@" in email else None
    except Exception:
        return None


def _gemini_account_email() -> str:
    """Read email from ~/.gemini/oauth_creds.json id_token; returns 'default' if unavailable."""
    cred_path = os.path.expanduser("~/.gemini/oauth_creds.json")
    try:
        with open(cred_path) as f:
            creds = json.load(f)
        email = _decode_id_token_email(creds.get("id_token", ""))
        return email or "default"
    except Exception:
        return "default"


# Warn this long before the agy access token lapses — while quota still flows
# and the operator can still act — unless keep-alive already owns renewal.
_AG_PRE_EXPIRY_WARNING_SECONDS = 10 * 60


def _ag_account_email() -> str:
    """Return the unresolved sentinel; this token file has no account claim."""
    return "default"


def _discover_antigravity_db_paths() -> list[Path]:
    """Return all conversation SQLite DBs under the agy CLI conversations dir."""
    base = os.path.expanduser("~/.gemini/antigravity-cli/conversations")
    bp = Path(base)
    if not bp.is_dir():
        return []
    return list(bp.glob("*.db"))


def _codex_account_email() -> str:
    """Read email from ~/.codex/auth.json (or $CODEX_HOME) id_token; 'default' if unavailable."""
    candidate_paths = [
        *(str(d / "auth.json") for d in _sidecar_attr("custom_login_dirs")("CODEX_HOME")),
        os.path.expanduser("~/.codex/auth.json"),
    ]
    for cred_path in candidate_paths:
        try:
            with open(cred_path) as f:
                creds = json.load(f)
            tokens = creds.get("tokens", {})
            if isinstance(tokens, dict):
                email = _decode_id_token_email(tokens.get("id_token", ""))
                if email:
                    return email
        except Exception:
            continue
    return "default"


# Global state for server-provided identity mapping and reset anchors
_ACCOUNT_IDENTITIES: dict[str, str] = {}
_GLOBAL_RESET_ANCHORS: dict[str, dict[str, str]] = {}

# Module-level credential cache (issue #272). Populated lazily by
# ``run_collection`` from ``GET /api/v1/fleet/config``; cleared on restart.
# Lives at module scope so ``run_collection`` (which is the only writer)
# can share it with the ``DaemonRunner``-level fetch in the heartbeat path.
_CREDENTIAL_CACHE: Any = None
# Credential discovery is useful even when quota polling is disabled or the
# provider has never produced usage events. Keep this scan independent from
# the normal collection schedule and throttle it to avoid repeatedly walking
# credential files on every heartbeat.
_CREDENTIAL_DISCOVERY_STATE: dict[str, dict[str, float]] = {"last_scanned_at": {}}


def _get_credential_cache() -> Any:
    """Lazily build the singleton CredentialCache (defers the import to
    keep the metrics-only path free of new deps)."""
    global _CREDENTIAL_CACHE
    sidecar = _facade()
    if sidecar._CREDENTIAL_CACHE is None:
        from scripts.sidecar_pkg.credentials import CredentialCache

        sidecar._CREDENTIAL_CACHE = CredentialCache(ttl_seconds=600)
    # Keep this module's copy in sync with the live singleton on ``sidecar``.
    _CREDENTIAL_CACHE = sidecar._CREDENTIAL_CACHE
    return sidecar._CREDENTIAL_CACHE


# (event provider_id, event_id) → (iterating provider_id, account_id) for
# events whose extractor retags them to another provider (opencode →
# minimax / ollama / opencode-*). The extractor's watermark is read under the
# *iterating* key, so after a successful push that key must advance too —
# otherwise a host whose opencode events all retag re-extracts the whole
# bootstrap window every cycle. Rebuilt on every extraction.
_EVENT_WATERMARK_ALIASES: dict[tuple[str, str], tuple[str, str]] = {}

# provider_id → {"account_id", "source"} for the identity this sidecar stamped
# on each event provider's data in the last collection cycle. ``source`` is
# "local" (discovered on this host), "tag" (operator tag / auto-hint) or
# "default" (nothing resolved). Shipped as ``identity_sources`` with the
# first ingest batch so the Fleet page can show *why* a card lands where
# it does. Rebuilt every cycle.
_IDENTITY_REPORT: dict[str, dict[str, str]] = {}

# The MiniMax Code runtime stores already read in this collection cycle.
#
# The ledger is scheduled under two ids: ``minimax_code`` (always — the
# client app is not an account) and ``minimax`` (when the host also has a
# MiniMax account, the quota provider). Both dispatch the same extractor, so
# without this the same rows would be read — and every event pushed — twice
# per cycle. The first id to reach a store collects it; the second finds it
# already taken. Cleared with the other per-cycle state.
_MINIMAX_CODE_STORES_READ: set[str] = set()

# Provider IDs that have event extractors. Per-account iteration loops over
# each of these and stamps events with the resolved ``account_id``.
_EVENT_PROVIDERS: frozenset[str] = frozenset(
    {
        "anthropic",
        "chatgpt",
        "gemini",
        "opencode",
        "antigravity",
        "xai",
        "hermes",
        "minimax",
        # MiniMax Code's own runtime ledger. A scheduling id of its own: the
        # ledger exists on every host that ran the client, while the
        # ``minimax`` *provider* only exists once the host has a MiniMax
        # account (a provider config row or a quota card). Sharing the
        # provider's id tied the ledger's collection to that account, so a
        # host with neither saw its usage only on full cycles (#928).
        "minimax_code",
    }
)

# The provider whose *identity* an event provider's events belong to, when
# the two differ. The MiniMax Code ledger is collected under its own
# scheduling id, but its events carry ``provider_id="minimax"`` and are
# tagged with the operator's MiniMax account — so the account hint and the
# taggable credential origin are the ``minimax`` provider's, not the
# scheduling id's. Without this the events would fall back to "default" and
# land in "Unassigned usage" the moment the ledger moved to its own id.
_EVENT_IDENTITY_PROVIDER: dict[str, str] = {"minimax_code": "minimax"}

# Event sources that are not providers: Hermes calls other providers' accounts, so
# its events belong to the provider each one used, never to a ``hermes`` account.
# No hint, no untagged origin and no ``provider:hermes`` manifest entry exists for
# these; the unresolved events report their own provider's origin instead.
_PASS_THROUGH_EVENT_PROVIDERS: frozenset[str] = frozenset({"hermes"})
# Hermes names an upstream it cannot map to a Runway provider ``hermes-<name>``
# (``hermes-nous``, ``hermes-openai``, ...). No provider row can exist for such
# an id either, so it is a pass-through name too. Mirrored by the server's
# ``is_pass_through_provider`` (a parity test pins the two together).
_PASS_THROUGH_PROVIDER_PREFIX = "hermes-"


def _is_pass_through_provider(provider_id: str) -> bool:
    """True for an event source that is never an account an operator can tag."""
    return provider_id in _sidecar_attr("_PASS_THROUGH_EVENT_PROVIDERS") or provider_id.startswith(
        _sidecar_attr("_PASS_THROUGH_PROVIDER_PREFIX")
    )


# Legacy single-account identity discovery, used when the server has no
# per-account config for a provider (back-compat for older servers and the
# fallback path). Each entry returns the ``account_id`` to use.
_LEGACY_EVENT_ACCOUNT_DISCOVERY: dict[str, Any] = {
    "anthropic": lambda: _sidecar_attr("discover_anthropic_email")() or "default",
    "chatgpt": lambda: _sidecar_attr("_codex_account_email")() or "default",
    "gemini": lambda: _sidecar_attr("_gemini_account_email")() or "default",
    # OpenCode's legacy helper requires a DB path argument, so wrap it.
    "opencode": (
        lambda: _sidecar_attr("_opencode_account_email")(
            _sidecar_attr("_discover_opencode_db_path")()
        )
    ),
    "antigravity": lambda: _sidecar_attr("_ag_account_email")() or "default",
    # Grok cards and usage events share email-first, user-ID-second identity.
    "xai": lambda: _sidecar_attr("_grok_account_identity")() or "default",
    "hermes": lambda: _sidecar_attr("_hermes_account_identity")() or "default",
    # The MiniMax Code auth bundle carries no email (the record is keyed by
    # an opaque provider id), so the local identity is the sentinel. The
    # events branch retargets it onto the operator's account through the
    # server's ``provider:minimax`` auto-hint.
    "minimax": lambda: _sidecar_attr("_minimax_code_account_identity")() or "default",
    # The MiniMax Code runtime ledger, collected under its own scheduling id
    # (see ``_EVENT_IDENTITY_PROVIDER``). Same local identity as ``minimax``:
    # the bundle carries no email either.
    "minimax_code": lambda: _sidecar_attr("_minimax_code_account_identity")() or "default",
}


def _collect_claude_session_names(out: list[dict[str, Any]]) -> None:
    """Names from the plain ``~/.claude/projects`` transcripts (not cowork)."""
    from scripts.sidecar_pkg import session_names
    from scripts.sidecar_pkg.event_extractors.anthropic import parse_anthropic_session_names

    records, scanned = parse_anthropic_session_names(
        _sidecar_attr("_discover_anthropic_log_paths")(), skip=session_names.file_unchanged
    )
    out.extend(records)
    session_names.stage_files(scanned)
    # Counts only: a name is never logged. A renamed transcript field would
    # otherwise make this a silent no-op.
    logging.debug(
        "session names: %d transcript(s) scanned, %d name(s) found", len(scanned), len(records)
    )


def _collect_opencode_session_names(out: list[dict[str, Any]]) -> None:
    """Titles of the sessions in ``opencode.db`` (kind ``generated``)."""
    from scripts.sidecar_pkg import session_names
    from scripts.sidecar_pkg.event_extractors.opencode import parse_opencode_session_names

    db_path = _sidecar_attr("_discover_opencode_db_path")()
    if db_path is None:
        return
    # The WAL carries the recent writes, so both files decide whether to rescan.
    inputs = [path for path in (db_path, Path(f"{db_path}-wal")) if path.exists()]
    if inputs and all(session_names.file_unchanged(path) for path in inputs):
        return
    signatures = {path: session_names.file_signature(path) for path in inputs}
    records = parse_opencode_session_names(db_path)
    if records is None:
        # A failed read (locked store) is not a scan: stage nothing, retry next cycle.
        logging.debug("session names: opencode store not readable")
        return
    out.extend(records)
    session_names.stage_files({p: sig for p, sig in signatures.items() if sig is not None})
    logging.debug("session names: opencode, %d name(s) found", len(records))


def _collect_hermes_session_names(out: list[dict[str, Any]]) -> None:
    """Titles of the sessions in every Hermes ``state.db`` (kind ``generated``)."""
    from scripts.sidecar_pkg import session_names
    from scripts.sidecar_pkg.event_extractors.hermes import parse_hermes_session_names

    found = 0
    # One database at a time: a locked or corrupt profile store must not hide the others' names,
    # and only its own signature stays unstaged so it is retried next cycle.
    for db_path in _sidecar_attr("_discover_hermes_db_paths")():
        # The WAL carries the recent writes, so both files decide whether to rescan.
        inputs = [path for path in (db_path, Path(f"{db_path}-wal")) if path.exists()]
        if not inputs or all(session_names.file_unchanged(path) for path in inputs):
            continue
        signatures = {path: session_names.file_signature(path) for path in inputs}
        records = parse_hermes_session_names([db_path])
        if records is None:
            # A failed read is not a scan: stage nothing for this store.
            logging.debug("session names: hermes store not readable")
            continue
        out.extend(records)
        found += len(records)
        session_names.stage_files({p: sig for p, sig in signatures.items() if sig is not None})
    logging.debug("session names: hermes, %d name(s) found", found)


def _collect_minimax_code_session_names(out: list[dict[str, Any]]) -> None:
    """Titles from every MiniMax Code runtime store (kind ``generated``)."""
    from scripts.sidecar_pkg import session_names
    from scripts.sidecar_pkg.event_extractors.minimax_code import (
        parse_minimax_code_session_names,
    )

    found = 0
    for db_path in _sidecar_attr("_discover_minimax_code_db_paths")():
        inputs = [path for path in (db_path, Path(f"{db_path}-wal")) if path.exists()]
        if inputs and all(session_names.file_unchanged(path) for path in inputs):
            continue
        signatures = {path: session_names.file_signature(path) for path in inputs}
        records = parse_minimax_code_session_names(db_path)
        if records is None:
            logging.debug("session names: minimax code store not readable")
            continue
        out.extend(records)
        found += len(records)
        session_names.stage_files({p: sig for p, sig in signatures.items() if sig is not None})
    logging.debug("session names: minimax code, %d name(s) found", found)


def _collect_codex_session_names(out: list[dict[str, Any]]) -> None:
    """Names of Codex threads (``threads.name`` / ``session_index.jsonl``)."""
    from scripts.sidecar_pkg.event_extractors.chatgpt import parse_chatgpt_session_names

    homes = [
        *_sidecar_attr("custom_login_dirs")("CODEX_HOME"),
        Path(os.path.expanduser("~/.codex")),
        Path(os.path.expanduser("~/.config/codex")),
    ]
    # custom_login_dirs does not drop the standard locations: scan each home once.
    unique = list(dict.fromkeys(home.resolve() for home in homes if home.is_dir()))
    records = parse_chatgpt_session_names(unique, _sidecar_attr("_discover_codex_log_paths")())
    out.extend(records)
    logging.debug("session names: %d codex name(s) found", len(records))


def _collect_antigravity_session_names(out: list[dict[str, Any]]) -> None:
    """Generated titles of agy conversations (``conversation_summaries.db``)."""
    from scripts.sidecar_pkg.event_extractors.antigravity import parse_antigravity_session_names

    summaries = Path(os.path.expanduser("~/.gemini/antigravity-cli/conversation_summaries.db"))
    if not summaries.is_file():
        return
    records = parse_antigravity_session_names(summaries)
    out.extend(records)
    logging.debug("session names: %d agy title(s) found", len(records))


#: provider_id -> ``collect(out)`` appending session-name records to ``out``
#: (``{provider_id, session_id, source_app, name, kind}``). Run once per cycle
#: right after that provider's events were extracted; see ``session_names.py``.
_SESSION_NAME_COLLECTORS: dict[str, Callable[[list[dict[str, Any]]], None]] = {
    "anthropic": _collect_claude_session_names,
    "opencode": _collect_opencode_session_names,
    "hermes": _collect_hermes_session_names,
    # The ledger's scheduling id (always scheduled); its events carry provider "minimax".
    "minimax_code": _collect_minimax_code_session_names,
    # Also under the provider id, so a cycle targeted at ``minimax`` names its sessions too.
    # A cycle running both scans twice; ``select_for_push`` keeps the last record per key.
    "minimax": _collect_minimax_code_session_names,
    "chatgpt": _collect_codex_session_names,
    "antigravity": _collect_antigravity_session_names,
}


def _collect_session_names_for_provider(provider_id: str, out: list[dict[str, Any]]) -> None:
    """Run the provider's name collector. Best-effort; a name is never logged."""
    collector = _sidecar_attr("_SESSION_NAME_COLLECTORS").get(provider_id)
    if collector is None:
        return
    try:
        collector(out)
    except Exception as exc:
        logging.warning("  [%s] session names skipped (%s)", provider_id, type(exc).__name__)
