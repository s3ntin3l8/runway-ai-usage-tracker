"""Provider event extraction and per-provider account extractors for the sidecar.

Split out of ``scripts/sidecar.py``. Helpers, discovery callables and state
still owned by ``sidecar`` (discovery functions, shared watermark/store state,
path expansion and opencode credential bindings) are read back from that module
at call time so a ``monkeypatch.setattr(sidecar, ...)`` still intercepts the
moved code. This module must not import ``scripts.sidecar`` at import time
(circular import); the facade-based helpers require ``sidecar`` to be loaded.
"""

from __future__ import annotations

import datetime
import json
import logging
import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Any

from scripts.sidecar_pkg.offline_queue import _sidecar_attr
from scripts.sidecar_pkg.opencode_credentials import key_binding as opencode_key_binding

# Names other modules read.
__all__ = [
    "_CANONICAL_MAP_LOADERS",
    "__extract_provider_id",
    "_build_canonical_hints_for_provider",
    "_directory_identity",
    "_extract_directory_events",
    "_extract_events_for_provider",
    "_make_account_extractor",
    "_make_account_extractor_antigravity",
    "_make_account_extractor_hermes",
    "_make_account_extractor_minimax_code",
    "_make_account_extractor_opencode",
    "_opencode_account_email",
    "_opencode_account_json_paths",
    "_opencode_local_key_binding",
    "_route_side_calls",
]


def _extract_events_for_provider(
    provider_id: str,
    account_ids: list[str],
    *,
    watermark: Any,
    bootstrap_days: int,
    out_events: list[dict[str, Any]],
    server_account_tag_hints: dict[str, dict[str, str]] | None = None,
    server_accounts_by_provider: dict[str, list[str]] | None = None,
    account_source: str | None = None,
) -> int:
    """Run the event extractor for ``provider_id`` once per ``account_ids``,
    stamping each event with the resolved identity. Errors on one account
    don't block the others (issue #272 acceptance: "Handle partial
    failure: if one account's credentials fail to fetch / decrypt, others
    continue.").

    ``server_account_tag_hints`` carries explicit operator tag mappings
    fetched from ``/fleet/config``'s ``account_tag_hints``
    payload. The opencode extractor needs them so events that
    ``_OC_CANONICAL_MAP`` retags to a canonical provider (e.g.
    ``minimax-coding-plan`` → ``minimax``) can land on the operator's
    chosen account_id rather than the synthetic ``"default"`` card —
    closes the MiniMax card-split.

    Returns the number of accounts whose extraction raised, so the caller
    can count them as collection errors — a silently failing extractor
    (#320) must show up on the Fleet page, not only in the sidecar log.
    """
    if not account_ids:
        return 0
    # Lazy import — these are only needed in the events branch.
    from scripts.sidecar_pkg.event_extractors.anthropic import poll_anthropic_events
    from scripts.sidecar_pkg.event_extractors.antigravity import parse_antigravity_events
    from scripts.sidecar_pkg.event_extractors.chatgpt import parse_chatgpt_events
    from scripts.sidecar_pkg.event_extractors.gemini import parse_gemini_events
    from scripts.sidecar_pkg.event_extractors.hermes import parse_hermes_events
    from scripts.sidecar_pkg.event_extractors.minimax_code import parse_minimax_code_events
    from scripts.sidecar_pkg.event_extractors.opencode import parse_opencode_events
    from scripts.sidecar_pkg.event_extractors.xai import parse_xai_events

    dispatch: dict[str, Any] = {
        "anthropic": _sidecar_attr("_make_account_extractor")(
            poll_anthropic_events,
            _sidecar_attr("_discover_anthropic_log_paths"),
            with_watermark=True,
        ),
        "chatgpt": _sidecar_attr("_make_account_extractor")(
            parse_chatgpt_events, _sidecar_attr("_discover_codex_log_paths")
        ),
        "gemini": _sidecar_attr("_make_account_extractor")(
            parse_gemini_events, _sidecar_attr("_discover_gemini_log_paths")
        ),
        "opencode": _sidecar_attr("_make_account_extractor_opencode")(parse_opencode_events),
        "antigravity": _sidecar_attr("_make_account_extractor_antigravity")(
            parse_antigravity_events
        ),
        # Completed Grok CLI turns in updates.jsonl carry per-turn usage.
        "xai": _sidecar_attr("_make_account_extractor")(
            parse_xai_events, _sidecar_attr("_discover_grok_updates_paths")
        ),
        "hermes": _sidecar_attr("_make_account_extractor_hermes")(parse_hermes_events),
        # MiniMax Code's own runtime ledger: one event per API request.
        "minimax": _sidecar_attr("_make_account_extractor_minimax_code")(parse_minimax_code_events),
        # The same ledger, collected under its own scheduling id so it runs
        # on every poll cycle instead of only on a full cycle (#928). The
        # events it produces still carry ``provider_id="minimax"``.
        "minimax_code": _sidecar_attr("_make_account_extractor_minimax_code")(
            parse_minimax_code_events
        ),
    }

    extractor = dispatch.get(provider_id)
    if extractor is None:
        return 0
    canonical_hints = _sidecar_attr("_build_canonical_hints_for_provider")(
        provider_id, server_account_tag_hints
    )

    failures = 0
    for account_id in account_ids:
        try:
            if account_source == "local" and provider_id in _LOGIN_SWITCH_PROVIDERS:
                watermark.note_login(provider_id, provider_id, account_id)
            extractor_options: dict[str, Any] = {"canonical_hints": canonical_hints}
            evts = extractor(account_id, watermark, bootstrap_days, **extractor_options)
        except Exception as e:
            # Keep the traceback: a bare ``str(e)`` is what hid #320's
            # type mismatch for several releases.
            logging.warning(
                f"  [{provider_id}/{account_id}] event extraction error: {e}", exc_info=True
            )
            failures += 1
            continue
        if evts:
            logging.info(f"  [{provider_id}/{account_id}] {len(evts)} new event(s)")
            # The extractor returns an owned list. Consume it in original order so
            # validated models do not coexist with a second complete payload list.
            evts.reverse()
            while evts:
                event = evts.pop()
                payload = event.model_dump(mode="json")
                if account_source and not payload.get("account_source"):
                    payload["account_source"] = account_source
                out_events.append(payload)
                ev_provider = getattr(event, "provider_id", provider_id)
                if (
                    ev_provider != provider_id
                    or getattr(event, "account_id", account_id) != account_id
                ):
                    _sidecar_attr("_EVENT_WATERMARK_ALIASES")[(ev_provider, event.event_id)] = (
                        provider_id,
                        account_id,
                    )
                del event
    return failures


# Providers whose logs carry no account: a changed local login must not claim them.
_LOGIN_SWITCH_PROVIDERS = frozenset({"anthropic", "chatgpt", "gemini", "xai"})


# Lazy loaders for canonical provider maps used when retargeting events.
_CANONICAL_MAP_LOADERS: dict[str, Callable[[], dict[str, tuple[str, str | None]]]] = {
    "opencode": lambda: (
        __import__(
            "scripts.sidecar_pkg.event_extractors.opencode", fromlist=["_OC_CANONICAL_MAP"]
        )._OC_CANONICAL_MAP
    ),
    "hermes": lambda: (
        __import__(
            "scripts.sidecar_pkg.event_extractors.hermes", fromlist=["_HERMES_CANONICAL_MAP"]
        )._HERMES_CANONICAL_MAP
    ),
}


def _build_canonical_hints_for_provider(
    provider_id: str,
    server_account_tag_hints: dict[str, dict[str, str]] | None,
) -> dict[str, dict[str, str]] | None:
    """Forward the canonical-provider hints so the opencode and hermes extractors
    can retarget events onto the operator's chosen account_id when
    their canonical map entry maps to a canonical provider
    (e.g. ``minimax``, ``kimi_coding``, ``ollama``).

    The server emits auto-hints under the canonical key
    (``provider:minimax``), but the events branch iterates under the
    iterating provider (``provider:opencode`` or ``provider:hermes``).
    Without this forward, an event retagged to ``minimax`` would land at
    ``(minimax, "default")`` even when the operator has a configured
    ``s3ntin318@gmail.com`` row.

    PR #318 round-2 review (Hermes warning #1): this forwarding is
    what closes the card-split. The branch-level ``scoped_accounts``
    previously walked every canonical provider too — that spread the
    MiniMax identity to unrelated opencode sub-providers
    (``opencode-openai``, ``opencode-anthropic``). The fix keeps
    ``scoped_accounts`` at the local identity and lets THIS forward
    (per-event inside the extractor) do the retag.

    Returns ``None`` for providers without canonical retag concept.
    """
    loader = _sidecar_attr("_CANONICAL_MAP_LOADERS").get(provider_id)
    if loader is None:
        return None
    canonical_map = loader()

    canonical_hints: dict[str, dict[str, str]] = {}
    for canonical_provider_id, _ in canonical_map.values():
        canonical_hint_map = (server_account_tag_hints or {}).get(canonical_provider_id, {})
        if canonical_hint_map:
            canonical_hints[canonical_provider_id] = dict(canonical_hint_map)
    return canonical_hints or None


def _extract_directory_events(
    provider_id: str,
    watermark: Any,
    bootstrap_days: int,
    hints: dict[str, dict[str, str]],
    out_events: list[dict[str, Any]],
    blocked: list[dict[str, str]],
    directories: list[tuple[str, str, set[str]]] | None = None,
) -> tuple[int, bool]:
    """A directory's logs belong to its own login, never another root's first identity.

    ``directories`` collects ``(account_id, source, transcript names)`` for
    every directory that holds logs.
    """
    from scripts.sidecar_pkg.event_extractors.anthropic import poll_anthropic_events
    from scripts.sidecar_pkg.event_extractors.chatgpt import parse_chatgpt_events
    from scripts.sidecar_pkg.identity import canonical_account_id

    claude = provider_id == "anthropic"
    env = "CLAUDE_CONFIG_DIR" if claude else "CODEX_HOME"
    name = "claude" if claude else "codex"
    roots = [
        *_sidecar_attr("custom_login_dirs")(env),
        Path.home() / f".{name}",
        _sidecar_attr("get_platform_config_dir")(name),
        Path.home() / ".config" / name,
    ]
    roots = list(dict.fromkeys(root.resolve() for root in roots))
    failures = 0
    manifest_complete = True
    seen: dict[tuple[str, str], int] = {}
    if not claude:
        # Outside the loop: entries must expire while no root is visible.
        watermark.prune_unread(provider_id, bootstrap_days)
    for root in roots:
        logs = root / ("projects" if claude else "sessions")
        if not logs.is_dir():
            continue
        identity = ""
        if claude:
            metadata = (
                Path.home() / ".claude.json"
                if root == (Path.home() / ".claude").resolve()
                else root / ".claude.json"
            )
            for metadata_path in (metadata, root / ".credentials.json"):
                try:
                    account = json.loads(metadata_path.read_text()).get("oauthAccount", {})
                    identity = account.get("emailAddress") or account.get("email") or ""
                    if isinstance(identity, str) and identity.strip():
                        break
                except (OSError, ValueError, AttributeError):
                    continue
        else:
            try:
                tokens = json.loads((root / "auth.json").read_text()).get("tokens", {})
                identity = (
                    _sidecar_attr("_decode_id_token_email")(tokens.get("id_token", ""))
                    or _sidecar_attr("_decode_id_token_email")(tokens.get("access_token", ""))
                    or ""
                )
            except (OSError, ValueError, AttributeError):
                logging.debug("Unable to identify log root %s", root)
        origin = f"path:{logs}"
        hinted = hints.get(provider_id, {}).get(origin)
        account_id = canonical_account_id(
            (identity if isinstance(identity, str) and identity.strip() else None) or hinted
        )
        source = "local" if account_id != "default" and identity else "tag" if hinted else "default"
        if source == "local":
            # Each root is its own login, so each records its own switches.
            watermark.note_login(f"{provider_id}|{origin}", provider_id, account_id)
        transcripts: set[str] = set()
        if directories is not None:
            directories.append((account_id, source, transcripts))
        since = watermark.last_pushed(provider_id, account_id) or (
            datetime.datetime.now(datetime.UTC) - datetime.timedelta(days=bootstrap_days)
        )
        try:
            watermark.start_scan(provider_id)
            paths = list(dict.fromkeys(path.resolve() for path in logs.glob("**/*.jsonl")))
            transcripts.update(path.stem for path in paths)
            if claude:
                events = poll_anthropic_events(paths, account_id, since, watermark)
            else:
                reads = watermark.begin_read(provider_id, account_id, paths, since, bootstrap_days)
                events = parse_chatgpt_events(
                    paths, account_id=account_id, since=since, reads=reads
                )
                watermark.finish_read(reads)
            before = len(out_events)
            for event in events:
                key = (account_id, event.event_id)
                previous_output = seen.get(key)
                if previous_output is not None and (
                    not claude or event.tokens_output <= previous_output
                ):
                    continue
                seen[key] = event.tokens_output
                payload = event.model_dump(mode="json")
                payload["account_source"] = source
                payload["credential_origin"] = origin
                out_events.append(payload)
            if len(out_events) > before and source == "default":
                blocked.append(
                    {
                        "provider_id": provider_id,
                        "credential_origin": origin,
                        "reason": "events_untagged",
                    }
                )
            if len(out_events) == before and source == "default":
                manifest_complete = (
                    False  # an idle unresolved root must not prune its pending origin
                )
        except Exception:
            logging.warning("Event extraction failed for directory %s", logs, exc_info=True)
            failures += 1
    return failures, manifest_complete


# Which of two directory identities says more about the host's login.
_SOURCE_RANK = {"local": 0, "tag": 1, "default": 2}


def _directory_identity(directories: list[tuple[str, str, set[str]]]) -> dict[str, str]:
    """The one identity a provider reports for its directories: the best-resolved
    one, the first directory winning a tie (custom directories come first)."""
    account_id, source, _ = min(directories, key=lambda entry: _SOURCE_RANK[entry[1]])
    return {"account_id": account_id, "source": source}


def _route_side_calls(
    directories: list[tuple[str, str, set[str]]],
) -> tuple[str, str, dict[str, tuple[str, str]]]:
    """``(account_id, source, by_session)`` for Claude Code's captured side calls.

    One account over all directories takes them all. With several, a call joins
    the directory holding its session's transcript; one found under no account,
    or under more than one, goes out as ``default``.
    """
    if len({account_id for account_id, _, _ in directories}) == 1:
        identity = _directory_identity(directories)
        return identity["account_id"], identity["source"], {}
    owners: dict[str, dict[str, str]] = {}
    for account_id, source, transcripts in directories:
        for session_id in transcripts:
            owners.setdefault(session_id, {}).setdefault(account_id, source)
    by_session = {
        session_id: next(iter(accounts.items()))
        for session_id, accounts in owners.items()
        if len(accounts) == 1
    }
    return "default", "default", by_session


# Readers that keep a position for a file they could not read.
_REMEMBERS_UNREAD = frozenset({"chatgpt", "gemini"})


def _make_account_extractor(parser: Any, paths_finder: Any, *, with_watermark: bool = False) -> Any:
    """Bind a parser to a path-discovery callable so we can pass ``account_id``."""

    def _extract(
        account_id: str,
        watermark: Any,
        bootstrap_days: int,
        *,
        canonical_hints: dict[str, dict[str, str]] | None = None,  # noqa: ARG001 — accepted for signature parity
    ) -> list:
        provider_id = __extract_provider_id(parser)
        watermark.start_scan(provider_id)
        paths = paths_finder()
        # Also without paths, so that expired entries are dropped.
        remembers = provider_id in _REMEMBERS_UNREAD
        if not paths and not remembers:
            return []
        # Path-list parsers take the whole ``list[Path]`` — passing one
        # ``Path`` at a time made the parser iterate a PosixPath and raise
        # ``TypeError`` (issue #320).
        paths_list = list(paths)
        since = watermark.last_pushed(provider_id, account_id) or (
            datetime.datetime.now(datetime.UTC) - datetime.timedelta(days=bootstrap_days)
        )
        parser_options = {"watermark": watermark} if with_watermark else {}
        if remembers:
            reads = watermark.begin_read(provider_id, account_id, paths_list, since, bootstrap_days)
            parser_options["reads"] = reads
        all_evts = parser(paths_list, account_id=account_id, since=since, **parser_options)
        if remembers:
            watermark.finish_read(reads)
        # Deduplicate by event_id across paths (the same session file can be
        # reachable via overlapping discovery roots).
        seen: set[str] = set()
        deduped = []
        for ev in all_evts:
            eid = ev.event_id
            if eid in seen:
                continue
            seen.add(eid)
            deduped.append(ev)
        return deduped

    return _extract


def _make_account_extractor_opencode(parser: Any) -> Any:
    def _extract(
        account_id: str,
        watermark: Any,
        bootstrap_days: int,
        *,
        canonical_hints: dict[str, dict[str, str]] | None = None,
    ) -> list:
        db_path = _sidecar_attr("_discover_opencode_db_path")()
        if db_path is None:
            return []
        since = watermark.last_pushed("opencode", account_id) or (
            datetime.datetime.now(datetime.UTC) - datetime.timedelta(days=bootstrap_days)
        )
        return parser(
            db_path,
            account_id=account_id,
            since=since,
            canonical_hints=canonical_hints,
        )

    return _extract


def _make_account_extractor_antigravity(parser: Any) -> Any:
    def _extract(
        account_id: str,
        watermark: Any,
        bootstrap_days: int,
        *,
        canonical_hints: dict[str, dict[str, str]] | None = None,  # noqa: ARG001 — accepted for signature parity
    ) -> list:
        db_paths = _sidecar_attr("_discover_antigravity_db_paths")()
        if not db_paths:
            return []
        since = watermark.last_pushed("antigravity", account_id) or (
            datetime.datetime.now(datetime.UTC) - datetime.timedelta(days=bootstrap_days)
        )
        return parser(db_paths, account_id=account_id, since=since)

    return _extract


def _make_account_extractor_hermes(parser: Any, state_file: Path | None = None) -> Any:
    """Bind Hermes parser to discovery callable, forwarding state_file and canonical hints.

    Deduplicates events by event_id across discovered databases as defense-in-depth
    against overlapping discovery paths (mirroring _make_account_extractor). Note that
    slice watermarks in hermes.py are account-scoped via state_key to prevent cross-account
    interference when scoped_accounts iterates multiple accounts.
    """

    def _extract(
        account_id: str,
        watermark: Any,
        bootstrap_days: int,
        *,
        canonical_hints: dict[str, dict[str, str]] | None = None,
    ) -> list:
        db_paths = _sidecar_attr("_discover_hermes_db_paths")()
        since = watermark.last_pushed("hermes", account_id) or (
            datetime.datetime.now(datetime.UTC) - datetime.timedelta(days=bootstrap_days)
        )
        # Finding no database is not "nothing to do": the slice watermark still
        # has to be compacted, and the parser is what compacts it (#926). A host
        # whose last Hermes database is gone is exactly the host whose
        # watermark is full of dead keys, so the parser runs even with no paths.
        all_evts = parser(
            db_paths,
            account_id=account_id,
            since=since,
            canonical_hints=canonical_hints,
            state_file=state_file,
        )
        # Defense-in-depth against future overlapping discovery paths (today each
        # parse_hermes_events slice emits unique event_ids).
        seen: set[str] = set()
        deduped = []
        for ev in all_evts:
            eid = getattr(ev, "event_id", None)
            if eid and eid in seen:
                continue
            if eid:
                seen.add(eid)
            deduped.append(ev)
        return deduped

    return _extract


def _make_account_extractor_minimax_code(parser: Any, state_file: Path | None = None) -> Any:
    """Bind the MiniMax Code parser to the runtime store discovery.

    The extractor keeps its own **id-based** cursor in ``state_file``: the
    runtime's ``ts`` is not globally monotonic (sessions interleave), so a
    timestamp watermark silently drops rows. The cursor is committed only
    after the server confirms the ingest — see
    ``minimax_code.commit_pending_state``.

    More than one store can exist on a host — a profile-scoped install keeps
    its ledger in ``~/.minimax-<profile>`` next to the default one — so every
    store is read. The cursor is keyed by database path, which is what makes
    that safe: each store advances on its own axis.

    The floor for a store that is seen for the first time is the **bootstrap
    window**, never the shared timestamp watermark: the watermark says "this
    provider's history up to T was pushed", which is only true for the store
    that was pushed — and the runtime's ``ts`` is not globally monotonic, so a
    timestamp floor drops rows even for that one store. The per-store id
    cursor is the only sound floor; the window applies to a store without one.
    """

    def _extract(
        account_id: str,
        watermark: Any,  # noqa: ARG001 — the id cursor is the floor, not the shared timestamp
        bootstrap_days: int,
        *,
        canonical_hints: dict[str, dict[str, str]] | None = None,  # noqa: ARG001 — accepted for signature parity
    ) -> list:
        db_paths = _sidecar_attr("_discover_minimax_code_db_paths")()
        if not db_paths:
            return []
        since = datetime.datetime.now(datetime.UTC) - datetime.timedelta(days=bootstrap_days)
        cursor_file = state_file
        if cursor_file is None:
            cursor_file = _sidecar_attr("get_sidecar_dir")() / "minimax_code_watermark.json"
        events: list = []
        for db_path in db_paths:
            # Read each store once per cycle, whichever scheduling id reaches
            # it first (see ``_MINIMAX_CODE_STORES_READ``).
            try:
                db_key = str(db_path.resolve())
            except OSError:
                db_key = str(db_path)
            if db_key in _sidecar_attr("_MINIMAX_CODE_STORES_READ"):
                continue
            parsed = parser(
                db_path,
                account_id=account_id,
                since=since,
                state_file=cursor_file,
            )
            # Marked only after the parse returned: a store that raises must
            # stay open for the other scheduling id, which would otherwise
            # skip it for the rest of the cycle — no retry, no error count.
            _sidecar_attr("_MINIMAX_CODE_STORES_READ").add(db_key)
            events.extend(parsed)
        # Defense-in-depth against overlapping discovery paths: a data dir that
        # was *copied* rather than symlinked holds the same rows under two
        # paths, and the same request would otherwise be pushed twice.
        seen: set[str] = set()
        deduped = []
        for ev in events:
            eid = getattr(ev, "event_id", None)
            if eid and eid in seen:
                continue
            if eid:
                seen.add(eid)
            deduped.append(ev)
        return deduped

    return _extract


def __extract_provider_id(parser: Any) -> str:
    """Return the provider_id a parser corresponds to. Used by the per-account
    watermark lookup so events from multiple accounts don't stomp on each
    other in the watermark file."""
    name = getattr(parser, "__module__", "")
    if "anthropic" in name:
        return "anthropic"
    if "chatgpt" in name:
        return "chatgpt"
    if "gemini" in name:
        return "gemini"
    if "xai" in name:
        return "xai"
    return "unknown"


def _opencode_account_email(db_path: Path | None) -> str:
    """Read email from the OpenCode SQLite `account` table; returns 'default' if unavailable.

    The OpenCode CLI stores a single account row keyed by email. Using the
    email as account_id keeps sidecar-pushed events aligned with the cards
    emitted by the server's web collector.
    """
    # Local evidence first: the server-propagated identity is fleet-wide and
    # would stamp this host's data with another host's account.
    # 1. Environment variable
    env_label = _sidecar_attr("os").getenv("OPENCODE_ACCOUNT_LABEL")
    if env_label:
        return env_label

    # 2. Local DB
    if db_path is not None and db_path.exists():
        try:
            conn = sqlite3.connect(str(db_path))
            try:
                cur = conn.cursor()
                cur.execute("SELECT email FROM account LIMIT 1")
                row = cur.fetchone()
                if row and row[0]:
                    return str(row[0])
            finally:
                conn.close()
        except Exception:
            logging.debug("Failed to read account email from OpenCode DB", exc_info=True)

    return "default"


def _opencode_account_json_paths() -> list[Path]:
    """``account.json`` files sitting next to an ``auth.json`` we can read.

    OpenCode writes both under the same data directory; ``~/.opencode/`` is
    the alternate install location mirrored by the registry's file rules.
    """
    out: list[Path] = []
    for auth_path in _sidecar_attr("expand_file_rule_paths")(
        ["~/.local/share/opencode/auth.json", "~/.opencode/auth.json"]
    ):
        candidate = auth_path.parent / "account.json"
        if candidate.exists() and candidate not in out:
            out.append(candidate)
    return out


def _opencode_local_key_binding(
    discovered_key: str | None, service: str = "opencode-go", auth_origin: str | None = None
) -> str:
    """Classify how confidently the on-disk OpenCode CLI state backs a key (#347).

    ``~/.local/share/opencode/auth.json`` holds exactly one key per service,
    so *within* a host there is only ever one ``opencode-go`` credential to
    find. What it cannot tell us on its own is whether that key is still the
    account the CLI considers active — ``account.json`` can.

    Returns one of:

    ``"single"``
        ``account.json``'s active record for ``service`` carries this exact
        key: the CLI has one live account for the service and the discovered
        key is it. Safe to fall back to the single-account auto-hint.
    ``"unknown"``
        No ``account.json``, no active record for ``service``, or nothing to
        compare against. ``auth.json`` can only hold one key per service, so
        this carries no contradicting evidence and the auto-hint stays
        allowed (preserves behavior for older CLI installs).
    ``"ambiguous"``
        ``account.json`` is present and *disagrees* with ``auth.json``: the
        discovered key is not the active record's key. Associating it with
        whatever account the server has configured would be a guess, so the
        auto-hint is suppressed and the credential stays Untagged.

    Candidates are paired with the credential that was actually found. When
    ``auth_origin`` names a specific ``auth.json`` (``path:…``), only *its*
    sibling ``account.json`` is consulted — a second install directory can
    neither outvote it nor be outvoted by it, because it describes a
    different credential. Environments without a path (env / keychain) have
    no sibling to pair with and fall back to every known location.

    Parsing is deliberately tolerant — a missing, truncated or
    schema-revised ``account.json`` degrades to ``"unknown"``, never to a
    wrong answer.
    """
    key = (discovered_key or "").strip()
    if not key:
        return "unknown"

    # opencode v2 owns credentials in its database; account.json is no longer
    # maintained, so the credential table is the evidence there.
    if auth_origin and auth_origin.startswith("path:"):
        origin_auth = Path(auth_origin[len("path:") :].split("#", 1)[0])
        v2_db = _sidecar_attr("v2_db_for_auth")(origin_auth)
        if v2_db is not None:
            return opencode_key_binding(v2_db, service, key)

    candidates = _sidecar_attr("_opencode_account_json_paths")()
    if auth_origin and auth_origin.startswith("path:"):
        sibling = Path(auth_origin[len("path:") :]).parent / "account.json"
        if sibling.exists():
            candidates = [sibling]

    for account_path in candidates:
        try:
            with open(account_path) as f:
                data = json.load(f)
        except Exception:
            logging.debug("OpenCode account metadata unreadable")
            continue
        if not isinstance(data, dict):
            continue
        active = data.get("active")
        accounts = data.get("accounts")
        if not isinstance(active, dict) or not isinstance(accounts, dict):
            continue
        active_id = active.get(service)
        if not isinstance(active_id, str) or not active_id:
            continue
        record = accounts.get(active_id)
        if not isinstance(record, dict):
            continue
        credential = record.get("credential")
        active_key = ""
        if isinstance(credential, dict):
            active_key = str(credential.get("key") or "").strip()
        if not active_key:
            return "unknown"
        return "single" if key == active_key else "ambiguous"

    return "unknown"
