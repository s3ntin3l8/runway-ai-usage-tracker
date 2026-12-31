"""Generic collector and log-path discovery helpers for the sidecar.

Split out of ``scripts/sidecar.py``. The provider rule loop and candidate
post-processing live in ``credential_rules`` and ``credential_cards``; per-provider
quirks live in the ``provider_hooks`` registry. Helpers and mutable state still
owned by ``sidecar`` (credential-origin helpers, session-name hooks and login-dir
state) are read back from the facade so tests that patch ``sidecar.<name>`` still
intercept.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from scripts.sidecar_pkg import local_paths
from scripts.sidecar_pkg.credential_cards import finalize_candidates
from scripts.sidecar_pkg.credential_rules import (
    RULE_HANDLERS,
    RuleContext,
    _grok_account_identity,
    _grok_auth_scope_entry,
    get_nested,
)
from scripts.sidecar_pkg.local_paths import split_dirs
from scripts.sidecar_pkg.offline_queue import _FacadeAttr, _sidecar_attr
from scripts.sidecar_pkg.provider_hooks import hooks_for

# Names other modules read.
__all__ = [
    "GenericCollector",
    "_SERVER_IDENTITY_PROVIDERS",
    "_discover_anthropic_log_paths",
    "_discover_codex_log_paths",
    "_discover_gemini_log_paths",
    "_discover_grok_updates_paths",
    "_discover_hermes_db_paths",
    "_discover_minimax_code_db_paths",
    "_discover_opencode_db_path",
    "_file_rule_paths_with_opencode_v2",
    "_grok_account_identity",
    "_grok_auth_scope_entry",
    "_hermes_account_identity",
    "_minimax_code_account_identity",
    "_reset_minimax_cursor_state",
    "custom_login_dirs",
]

os = _FacadeAttr("os")
platform = _FacadeAttr("platform")

# Providers whose server collector can ask the upstream API for the identity
# of the exact credential source currently pinned in TokenCache. Keep this in
# sync with the identity-promotion branch in
# CollectorManager._collect_with_source_failover; providers need both sides
# enabled before sidecar credentials can be sent for identity verification.
# Other unidentified credentials stay pending for operator assignment and are
# not transmitted to discover that no identity endpoint exists. (ChatGPT's tokens
# usually carry the email in a JWT claim the sidecar decodes; a cookie or token that
# doesn't is verified through the usage endpoint, which reports the account's email.)
_SERVER_IDENTITY_PROVIDERS = frozenset(
    {"antigravity", "anthropic", "anthropic_console", "chatgpt", "gemini", "github", "opencode"}
)


def custom_login_dirs(env_name: str) -> list[Path]:
    """Directories named by ``env_name`` and the matching sidecar config key.

    Order: env var first, then config; deduplicated. Not filtered against the
    standard ``~/.claude`` / ``~/.codex`` locations — ``expand_file_rule_paths``
    drops files it has already returned.
    """
    dirs: list[Path] = []
    remote = _sidecar_attr("_LOGIN_DIR_REMOTE").get(
        local_paths.LOGIN_DIR_CONFIG_KEYS.get(env_name, ""), []
    )
    for raw in [
        *split_dirs(os.getenv(env_name, "")),
        *local_paths.LOGIN_DIR_EXTRAS.get(env_name, []),
        *remote,
    ]:
        p = Path(os.path.expanduser(raw))
        try:
            if raw in remote and (not p.is_absolute() or p.is_file()):
                logging.debug("Fleet login directory is not a directory on this host: %s", p)
                continue
            p = p.resolve()
        except OSError:
            logging.debug("Unable to resolve login directory: %s", p)
            continue
        if p not in dirs:
            dirs.append(p)
    return dirs


def _file_rule_paths_with_opencode_v2(paths: list) -> list[tuple[Path, Path | None]]:
    """``expand_file_rule_paths`` as ``(path, v2_db)`` pairs, plus superseded opencode paths.

    ``v2_db`` is the opencode v2 database that supersedes an opencode ``auth.json``
    (None for every other file). It is resolved once here, so the file loop reads
    exactly the database that was detected. A fresh v2 install never writes
    ``auth.json``, so the file may not exist even though the credentials are in
    ``opencode.db`` — keep such a path as a virtual candidate; the file loop reads
    the database instead of the file.
    """
    existing = _sidecar_attr("expand_file_rule_paths")(paths)
    out: list[tuple[Path, Path | None]] = [
        (p, _sidecar_attr("v2_db_for_auth")(p)) for p in existing
    ]
    for path_str in paths:
        for resolved in _sidecar_attr("resolve_paths")(path_str):
            if resolved not in existing and not resolved.exists():
                v2_db = _sidecar_attr("v2_db_for_auth")(resolved)
                if v2_db is not None:
                    out.append((resolved, v2_db))
    return out


# --- Generic Collector Engine ---


class GenericCollector:
    """Orchestrates data collection based on registry rules."""

    get_nested = staticmethod(get_nested)

    @staticmethod
    def collect_provider(
        provider_id: str,
        config: dict[str, Any],
        *,
        account_label_hints: dict[str, dict[str, str]] | None = None,
    ) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
        """Run all rules for a single provider and return ``(results, blocked_origins)``.

        ``results`` is the list of metric cards (token cards + quota cards)
        suitable for shipping to ``/fleet/ingest``. ``blocked_origins`` is a
        list of ``{"provider_id": str, "credential_origin": str}`` entries
        describing the credentials whose ``account_id`` could not be
        resolved via local discovery or the ``account_label_hints`` hint
        map. Those cards were extracted but not shipped - the sidecar
        reports them via ``POST /fleet/credentials/manifest`` so the
        operator can resolve them in the fleet UI (silent-listener model;
        see PR #288).

        ``account_label_hints`` is ``{provider_id: {credential_origin: account_id, ...}}``,
        forwarded by ``run_collection`` from the server's most recent
        ``/fleet/config`` response. When a rule's ``origin_descriptor``
        matches a hint, the hinted ``account_id`` is used as the fallback
        before the block triggers.
        """
        from scripts.sidecar_pkg import source_consent as consent
        from scripts.sidecar_pkg.source_catalog import catalog, trusted_rule

        name = config.get("name", provider_id)
        icon = config.get("icon", "❓")
        rules = config.get("rules", [])
        provider_hints = (account_label_hints or {}).get(provider_id, {})

        tickets = {source_id: consent.POLICY.ticket(source_id) for source_id in catalog()}
        token_candidates: list[tuple[dict[str, Any], str, str]] = []
        browser_tokens: dict[str, Any] = {}
        results: list[dict[str, Any]] = []
        hooks = hooks_for(provider_id)

        for rule in rules:
            if (
                platform.system() == "Darwin"
                and rule.get("type")
                in {"claude_code_keychain", "claude_desktop_oauth", "keychain", "cookie", "exec"}
                and not trusted_rule(provider_id, rule)
            ):
                continue
            with consent.rule_scope(provider_id, rule):
                rule_type = rule.get("type")
                handler = RULE_HANDLERS.get(rule_type) if isinstance(rule_type, str) else None
                if handler is None:
                    continue
                handler(
                    RuleContext(
                        provider_id=provider_id,
                        icon=icon,
                        rule=rule,
                        mapping=rule.get("mapping", {}),
                        token_candidates=token_candidates,
                        browser_tokens=browser_tokens,
                        results=results,
                        hooks=hooks,
                    )
                )

        return finalize_candidates(
            provider_id,
            name=name,
            icon=icon,
            provider_hints=provider_hints,
            token_candidates=token_candidates,
            browser_tokens=browser_tokens,
            results=results,
            hooks=hooks,
            tickets=tickets,
        )


# --- Main Loop ---


def _discover_anthropic_log_paths() -> list[Path]:
    """Return all .jsonl files under ~/.claude/projects (and CLAUDE_CONFIG_DIR)."""
    dirs: list[str] = []
    for p in _sidecar_attr("custom_login_dirs")("CLAUDE_CONFIG_DIR"):
        proj = str(p if p.name == "projects" else p / "projects")
        if os.path.isdir(proj) and proj not in dirs:
            dirs.append(proj)
    for candidate in [
        os.path.expanduser("~/.claude/projects"),
        os.path.expanduser("~/.config/claude/projects"),
    ]:
        if os.path.isdir(candidate) and candidate not in dirs:
            dirs.append(candidate)
    paths: list[Path] = []
    for d in dirs:
        paths.extend(Path(d).glob("**/*.jsonl"))
    return paths


def _discover_codex_log_paths() -> list[Path]:
    """Return all .jsonl files under the Codex session directories."""
    candidate_dirs = [
        *(str(d / "sessions") for d in _sidecar_attr("custom_login_dirs")("CODEX_HOME")),
        os.path.expanduser("~/.codex/sessions"),
        os.path.expanduser("~/.config/codex/sessions"),
    ]
    paths: list[Path] = []
    for d in candidate_dirs:
        dp = Path(d)
        if dp.is_dir():
            paths.extend(dp.glob("**/*.jsonl"))
    return paths


def _discover_gemini_log_paths() -> list[Path]:
    """Return all .jsonl session files under the Gemini session directories."""
    candidate_dirs = [
        os.path.expanduser("~/.gemini/tmp/ai-usage-tracker/chats"),
        os.path.expanduser("~/.gemini/tmp/gemini/chats"),
        os.path.expanduser("~/.gemini/tmp/sessions"),
        os.path.expanduser("~/.gemini/sessions"),
        os.path.expanduser("~/.config/gemini/sessions"),
    ]
    # Also scan worktree-specific chats dirs under ~/.gemini/tmp
    tmp_base = os.path.expanduser("~/.gemini/tmp")
    if os.path.isdir(tmp_base):
        for item in os.listdir(tmp_base):
            chats_dir = os.path.join(tmp_base, item, "chats")
            if os.path.isdir(chats_dir) and chats_dir not in candidate_dirs:
                candidate_dirs.append(chats_dir)
    paths: list[Path] = []
    for d in candidate_dirs:
        dp = Path(d)
        if dp.is_dir():
            paths.extend(dp.glob("session-*.jsonl"))
    return paths


def _discover_opencode_db_path() -> Path | None:
    """Return the path to the OpenCode SQLite database, or None if not found.

    The OpenCode CLI has shipped its SQLite database under two different
    locations: the XDG-conformant ``~/.local/share/opencode/opencode.db``
    (default) and the flatter ``~/.opencode/opencode.db`` (seen on some
    Linux installs). Check both so token usage events get ingested
    regardless of which the local install chose; the missing path is a
    no-op on platforms that use neither.

    ``OPENCODE_DB`` (opencode v2's own override) is authoritative when set:
    ``~`` expands to ``$HOME`` and counts as absolute (as in opencode itself);
    anything else is relative to ``~/.local/share/opencode``. A missing target
    returns None rather than falling back to the defaults — silently reading a
    different install's DB would ingest the wrong data.
    """
    override = os.environ.get("OPENCODE_DB", "").strip()
    if override and override != ":memory:":
        raw = Path(os.path.expanduser(override))
        target = (
            raw if raw.is_absolute() else Path(os.path.expanduser("~/.local/share/opencode")) / raw
        )
        return target if target.exists() else None
    candidates = [
        os.path.expanduser("~/.local/share/opencode/opencode.db"),
        os.path.expanduser("~/.opencode/opencode.db"),
    ]
    for p in candidates:
        path = Path(p)
        if path.exists():
            return path
    return None


def _discover_grok_updates_paths() -> list[Path]:
    """Return Grok CLI ``updates.jsonl`` and agent-host ``usage.json`` files."""
    grok_home = os.environ.get("GROK_HOME") or "~/.grok"
    root = Path(os.path.expanduser(grok_home))
    paths: list[Path] = []
    sessions_dir = root / "sessions"
    if sessions_dir.is_dir():
        paths.extend(sorted(sessions_dir.rglob("updates.jsonl")))
    agent_host_dir = root / "agent-host" / "sessions"
    if agent_host_dir.is_dir():
        paths.extend(sorted(agent_host_dir.glob("*/usage.json")))
    return paths


def _discover_hermes_db_paths() -> list[Path]:
    """Return Hermes Agent state.db SQLite paths (default and named profiles)."""
    from scripts.sidecar_pkg.event_extractors.hermes import (
        _discover_hermes_db_paths as _disc,
    )

    return _disc()


def _hermes_account_identity() -> str:
    """Return Hermes account identity label (defaults to 'default')."""
    return os.getenv("HERMES_ACCOUNT_LABEL") or "default"


def _reset_minimax_cursor_state() -> None:
    """Drop a MiniMax Code cursor advance parked by an earlier cycle.

    The advance is parked before the push and committed only once the
    server confirms the ingest. A cycle that dies in between must not
    leave it behind: the next cycle would commit it and step the cursor
    over rows that were never stored.
    """
    try:
        from scripts.sidecar_pkg.event_extractors.minimax_code import discard_pending_state

        discard_pending_state()
    except Exception:  # pragma: no cover - the extractor is optional
        pass


def _discover_minimax_code_db_paths() -> list[Path]:
    """Return every MiniMax Code runtime store path, or an empty list.

    The runtime anchors its store on ``homedir()``, so the default path works
    on Linux, macOS and Windows. A host can hold more than one store: a
    profile-scoped install keeps its ledger in ``~/.minimax-<profile>`` next
    to the default one, and the runtime's environment can point at another.
    All of them are read.
    """
    from scripts.sidecar_pkg.event_extractors.minimax_code import discover_runtime_stores

    return discover_runtime_stores()


def _minimax_code_account_identity() -> str:
    """Return the MiniMax Code account identity label (defaults to 'default').

    The runtime's auth bundle carries no email — its record is keyed by an
    opaque provider id — so there is no local identity to derive. The
    events branch retargets the events onto the operator's account through
    the server's ``provider:minimax`` auto-hint.
    """
    return "default"
