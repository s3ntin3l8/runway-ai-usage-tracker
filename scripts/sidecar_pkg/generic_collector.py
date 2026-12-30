"""Generic collector and log-path discovery helpers for the sidecar.

Split out of ``scripts/sidecar.py``. Helpers and mutable state still owned by
``sidecar`` (credential-origin helpers, session-name hooks and login-dir state)
are read back from the facade so tests that patch ``sidecar.<name>`` still
intercept.
"""

from __future__ import annotations

import datetime
import json
import logging
import subprocess
import time
from pathlib import Path
from typing import Any

from scripts.sidecar_pkg import local_paths
from scripts.sidecar_pkg.entry_credentials import (
    entry_candidates,
    entry_origin,
    windows_entry_candidates,
)
from scripts.sidecar_pkg.grok_login import (
    grok_credential_origin,
    grok_login_entry,
    is_cursor_token,
    is_unified_entry,
)
from scripts.sidecar_pkg.identity import is_entry_keyed_origin
from scripts.sidecar_pkg.local_paths import split_dirs
from scripts.sidecar_pkg.offline_queue import _FacadeAttr, _sidecar_attr
from scripts.sidecar_pkg.opencode_credentials import load_auth_view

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

    @staticmethod
    def get_nested(data: Any, key_path: str) -> Any:
        """Get nested value from dict using dot notation or list of keys.
        Supports fallback syntax using '|' (e.g. 'pathA|pathB').
        """
        if isinstance(key_path, str) and "|" in key_path:
            for path in key_path.split("|"):
                val = GenericCollector.get_nested(data, path)
                if val:
                    return val
            return None

        if not isinstance(key_path, str):
            current = data
            for k in key_path:
                if not isinstance(current, dict):
                    return None
                current = current.get(k)
            return current

        # A key may itself contain dots (gh's ``github.com`` host), so try the
        # longest matching prefix at each level, like the server's resolver. A prefix
        # containing ``*`` is a glob over that level's keys (sorted, so a rewritten file
        # can't change which entry wins); a glob returns the match whose record is
        # still valid, falling back to the first truthy match.
        parts = key_path.split(".")
        if not isinstance(data, dict):
            return None
        for i in range(len(parts), 0, -1):
            head = ".".join(parts[:i])
            rest = ".".join(parts[i:])
            last = i == len(parts)
            if "*" in head:
                pattern = _sidecar_attr("_key_glob")(head)
                candidates = []
                for key in sorted(k for k in data if isinstance(k, str) and pattern.fullmatch(k)):
                    found = data[key] if last else GenericCollector.get_nested(data[key], rest)
                    if found:
                        candidates.append((data[key], found))
                if candidates:
                    # A glob must not hand out a dead record just because its
                    # key sorts first. When the matched records carry an
                    # expiry, the one that is still valid wins — and because
                    # the choice depends only on the record, every mapping key
                    # walking the same glob picks the same record, so a token
                    # and its expiry never come from two different records.
                    dated = []
                    for record, found in candidates:
                        expiry = _sidecar_attr("_record_expiry")(record)
                        if expiry is not None:
                            dated.append((found, expiry))
                    if dated:
                        live = [pair for pair in dated if pair[1] > time.time() + 60]
                        return max(live or dated, key=lambda pair: pair[1])[0]
                    return candidates[0][1]
            elif head in data:
                if last:
                    return data[head]
                found = GenericCollector.get_nested(data[head], rest)
                if found is not None:
                    return found
        return None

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
        results: list[dict[str, Any]] = []
        blocked_origins: list[dict[str, str]] = []
        token_candidates: list[tuple[dict[str, Any], str, str]] = []
        browser_tokens: dict[str, Any] = {}

        name = config.get("name", provider_id)
        icon = config.get("icon", "❓")
        rules = config.get("rules", [])
        provider_hints = (account_label_hints or {}).get(provider_id, {})

        from scripts.sidecar_pkg import source_consent as consent
        from scripts.sidecar_pkg.source_catalog import catalog, source_for_origin, trusted_rule

        tickets = {source_id: consent.POLICY.ticket(source_id) for source_id in catalog()}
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
                mapping = rule.get("mapping", {})
                # Fresh per rule: a branch that finds nothing must not carry the
                # previous rule's candidate into its own origin.
                candidate_tokens: dict[str, Any] = {}

                # 1. Environment Variables
                if rule_type == "env":
                    val = os.getenv(rule.get("variable"))
                    if val:
                        target = mapping.get("value")
                        # GITHUB_TOKEN and GH_TOKEN set to one value are one credential.
                        already_found = any(c.get(target) == val for c, _, _ in token_candidates)
                        if target and not already_found:
                            env_candidate = {target: val}
                            token_candidates.append(
                                (
                                    env_candidate,
                                    _sidecar_attr("fingerprinted_credential_origin")(
                                        f"env:{rule.get('variable')}", provider_id, env_candidate
                                    ),
                                    "env",
                                )
                            )

                # 2. Local Files (JSON/YAML)
                elif rule_type == "file":
                    # expand_file_rule_paths resolves plain paths exactly and
                    # expands glob patterns (e.g. kimi-cli's per-install
                    # kimi-code-env-<hash>.json), freshest match last.
                    # Per rule on purpose: two rules may map one file differently.
                    seen_files: set[str] = set()
                    for path, v2_db in _sidecar_attr("_file_rule_paths_with_opencode_v2")(
                        rule.get("paths", [])
                    ):
                        # Distinct spellings of one file (`~/.config/gh` vs the
                        # platform config dir) must yield a single candidate.
                        try:
                            real = str(Path(path).resolve())
                        except OSError:
                            real = str(path)
                        if real in seen_files:
                            continue
                        seen_files.add(real)
                        try:
                            fmt = rule.get("format", "json")
                            if v2_db is not None:
                                # opencode v2 keeps credentials in its database and never
                                # reads auth.json again; the file (if any) is a stale leftover.
                                # The view has the legacy shape, so the mapping is unchanged.
                                data = load_auth_view(v2_db)
                                if data is None:
                                    continue
                            else:
                                # JSONC (the Copilot CLI's config.json carries // header lines)
                                # may start with a BOM on Windows.
                                with open(
                                    path, encoding="utf-8-sig" if fmt == "jsonc" else None
                                ) as f:
                                    if fmt == "yaml":
                                        data = _sidecar_attr("parse_simple_yaml")(f.read())
                                    elif fmt == "jsonc":
                                        data = json.loads(_sidecar_attr("_strip_jsonc")(f.read()))
                                    else:
                                        data = json.load(f)

                            candidate_tokens = {}
                            for key_path, target in mapping.items():
                                val = GenericCollector.get_nested(data, key_path)
                                if val:
                                    candidate_tokens[target] = val
                            if provider_id == "kimi_coding" and candidate_tokens.get(
                                "cli_access_token"
                            ):
                                device_id = _sidecar_attr("read_kimi_cli_device_id")(Path(path))
                                if device_id:
                                    candidate_tokens["cli_device_id"] = device_id
                            if provider_id == "anthropic" and isinstance(data, dict):
                                oauth_account = data.get("oauthAccount", {})
                                if isinstance(oauth_account, dict):
                                    email = oauth_account.get("emailAddress") or oauth_account.get(
                                        "email"
                                    )
                                    if email:
                                        candidate_tokens["account_id"] = email
                                if not candidate_tokens.get("account_id") and candidate_tokens.get(
                                    "oauth_token"
                                ):
                                    email = _sidecar_attr("discover_anthropic_oauth_email")(
                                        Path(path)
                                    )
                                    if email:
                                        candidate_tokens["account_id"] = email
                                oauth_data = data.get("claudeAiOauth")
                                expires_at = (
                                    oauth_data.get("expiresAt")
                                    if isinstance(oauth_data, dict)
                                    else None
                                )
                                if isinstance(expires_at, int | float) and expires_at > 0:
                                    # Anthropic stores this as milliseconds since epoch,
                                    # matching IdentityExtractor.exp_from_tokens.
                                    candidate_tokens["expiry_date"] = str(int(expires_at))
                            # ``every_entry``: each matching entry is its own credential,
                            # scoped by its key once the file holds more than one.
                            found: list[tuple[str | None, dict[str, Any]]] = (
                                list(entry_candidates(data, mapping))
                                if rule.get("every_entry")
                                else [(None, candidate_tokens)]
                                if candidate_tokens
                                else []
                            )
                            for entry_key, tokens in found:
                                # Two entries or files can hold one token (copilot's apps.json
                                # and the older hosts.json, or gh's hosts.yml): one credential.
                                duplicate_key = tokens.get("api_key")
                                if duplicate_key and any(
                                    c.get("api_key") == duplicate_key
                                    for c, _, _ in token_candidates
                                ):
                                    continue
                                origin = _sidecar_attr("fingerprinted_credential_origin")(
                                    f"path:{Path(path).resolve()}", provider_id, tokens
                                )
                                if entry_key is not None and len(found) > 1:
                                    origin = entry_origin(origin, entry_key)
                                token_candidates.append((tokens, origin, "file"))
                                logging.info(f"  [{provider_id}] token file matched: {path}")
                            if not found and not rule.get("keyless_ok"):
                                # A readable file with none of the mapped keys fails silently
                                # (a logged-out CLI, a moved token). Say so once per file;
                                # key names only, never values. ``keyless_ok`` rules point at
                                # files that normally hold no token (e.g. keychain users).
                                _sidecar_attr("_log_keyless_file_once")(provider_id, str(path))
                        except Exception as e:
                            logging.debug(f"Error reading file {path}: {e}")

                elif rule_type == "claude_desktop_oauth" and platform.system() == "Darwin":
                    from scripts.sidecar_pkg.claude_desktop import read_oauth_candidates

                    token_candidates.extend(
                        (tokens, origin, "claude_oauth")
                        for tokens, origin in read_oauth_candidates(
                            Path.home() / "Library/Application Support/Claude/config.json"
                        )
                    )

                elif rule_type == "claude_code_keychain" and platform.system() == "Darwin":
                    from scripts.sidecar_pkg.claude_code_keychain import read_candidates

                    token_candidates.extend(
                        (tokens, origin, "claude_oauth")
                        for tokens, origin in read_candidates(
                            _sidecar_attr("local_keychain_login_dirs")(),
                            mapping,
                        )
                    )

                # 3. Legacy generic macOS Keychain rules
                elif rule_type == "keychain" and platform.system() == "Darwin":
                    try:
                        from scripts.sidecar_pkg.keychain_client import registry_group
                        from scripts.sidecar_pkg.macos_keychain_store import read_secret

                        raw_bytes = read_secret(
                            rule.get("service_name"),
                            rule.get("account"),
                            group=registry_group(str(rule.get("service_name"))),
                        )
                        if raw_bytes is not None:
                            raw = raw_bytes.decode().strip()
                            fmt = rule.get("format", "raw")
                            data = None
                            if fmt == "json":
                                data = json.loads(raw)
                            elif fmt == "keyring_json":
                                from scripts.sidecar_pkg.keyring_value import decode_document

                                data = decode_document(raw)
                            if data is not None:
                                candidate_tokens = {}
                                for key_path, target in mapping.items():
                                    val = GenericCollector.get_nested(data, key_path)
                                    if val:
                                        candidate_tokens[target] = val
                                if provider_id == "anthropic" and isinstance(data, dict):
                                    oauth_account = data.get("oauthAccount", {})
                                    if isinstance(oauth_account, dict):
                                        email = oauth_account.get(
                                            "emailAddress"
                                        ) or oauth_account.get("email")
                                        if email:
                                            candidate_tokens["account_id"] = email
                            elif fmt not in ("json", "keyring_json"):
                                # The plain-text format: the stored value is the
                                # secret itself. An envelope format never falls
                                # through here - a payload we cannot decode must
                                # not be pushed as if it were the credential.
                                target = mapping.get("value")
                                if target:
                                    candidate_tokens = {target: raw}
                            if candidate_tokens:
                                service = rule.get("service_name", "")
                                account = rule.get("account")
                                origin = (
                                    f"keychain:{service}:{account}"
                                    if account
                                    else f"keychain:{service}"
                                )
                                token_candidates.append((candidate_tokens, origin, "keychain"))
                    except Exception:
                        logging.debug("Keychain credential unavailable")

                # 4. Windows Credential Manager
                elif (
                    rule_type == "windows_credential"
                    and "target_prefix" in rule
                    and platform.system() == "Windows"
                ):
                    target = mapping.get("value")
                    suffix = rule.get("target_suffix")
                    if target and suffix:
                        matches = windows_entry_candidates(
                            rule["target_prefix"],
                            suffix,
                            target,
                            {c[target] for c, _, _ in token_candidates if c.get(target)},
                        )
                        token_candidates.extend(
                            (tokens, origin, "keychain") for tokens, origin in matches
                        )

                elif rule_type == "windows_credential" and platform.system() == "Windows":
                    val = _sidecar_attr("get_windows_credential")(rule.get("target"))
                    if val:
                        target = mapping.get("value")
                        if target:
                            token_candidates.append(
                                ({target: val}, f"keychain:{rule.get('target')}", "keychain")
                            )

                # 4b. Windows Credential Manager, JSON document
                #
                # Some CLIs store a whole token bundle as JSON in the Credential
                # Manager (agy does: its OAuth token lives under the target
                # "gemini:antigravity"). The bundle is read fresh - no cache - so
                # a token agy just renewed is picked up on the next cycle.
                elif rule_type == "windows_credential_json" and platform.system() == "Windows":
                    from scripts.sidecar_pkg.wincred import read_json_credential

                    document = read_json_credential(rule.get("target"))
                    if document:
                        candidate_tokens = {}
                        for key_path, target in mapping.items():
                            val = GenericCollector.get_nested(document, key_path)
                            if val:
                                candidate_tokens[target] = val
                        if candidate_tokens:
                            token_candidates.append(
                                (
                                    candidate_tokens,
                                    f"keychain:{rule.get('target')}",
                                    "keychain",
                                )
                            )
                            logging.info(
                                f"  [{provider_id}] Credential Manager entry matched: {rule.get('target')}"
                            )

                # 5. Browser Cookies
                elif rule_type == "cookie":
                    name_to_find = rule.get("name")
                    # One candidate per browser profile: on macOS for every provider,
                    # elsewhere for the Console, whose profiles may be signed in to
                    # different organizations.
                    if platform.system() == "Darwin" or provider_id == "anthropic_console":
                        target = mapping.get("value")
                        if target:
                            extractor = _sidecar_attr("BrowserCookieExtractor")
                            found = (
                                extractor.get_macos_candidates(
                                    provider_id, rule.get("domains", []), name_to_find
                                )
                                if platform.system() == "Darwin"
                                else extractor.get_store_candidates(
                                    provider_id, rule.get("domains", []), name_to_find, target
                                )
                            )
                            for val, origin in found:
                                token_candidates.append(({target: val}, origin, "cookie"))
                        continue
                    for domain in rule.get("domains", []):
                        val = _sidecar_attr("BrowserCookieExtractor").get_cookie(
                            domain,
                            name_to_find,
                            provider_id,
                            mapping.get("value"),
                        )
                        if val:
                            target = mapping.get("value")
                            if target:
                                browser_tokens[target] = val
                                logging.info(
                                    f"  [{provider_id}] cookie '{name_to_find}' found on {domain}"
                                )
                                break

                # 6. Execute Command (e.g. git config)
                elif rule_type == "exec":
                    if platform.system() == "Darwin":
                        # gh delegates to native credential helpers; never launch
                        # an uncontrolled security requester from the scraper.
                        from scripts.sidecar_pkg.keychain_client import GITHUB_CLI_GROUP
                        from scripts.sidecar_pkg.keyring_value import decode_envelope
                        from scripts.sidecar_pkg.macos_keychain_store import (
                            KeychainError,
                            read_secret,
                        )

                        if (
                            provider_id == "github"
                            and consent.service_ticket("gh:github.com") is not None
                        ):
                            try:
                                raw = read_secret("gh:github.com", group=GITHUB_CLI_GROUP)
                                # gh stores through go-keyring, which wraps the token
                                # in a "go-keyring-base64:" envelope on macOS.
                                token = decode_envelope(raw.decode()) if raw else None
                                if token:
                                    target = mapping.get("value")
                                    if target:
                                        token_candidates.append(
                                            (
                                                {target: token},
                                                "keychain:GitHub CLI",
                                                "keychain",
                                            )
                                        )
                            except (KeychainError, UnicodeError):
                                # Fails closed. Never log the exception: a decode
                                # error can carry secret bytes.
                                logging.debug("Keychain credential unavailable")
                        continue
                    try:
                        cmd = rule.get("command")
                        if cmd:
                            result = subprocess.run(
                                cmd,
                                capture_output=True,
                                text=True,
                                timeout=5,
                                creationflags=_sidecar_attr("_subprocess_creationflags")(),
                            )
                            if result.returncode == 0:
                                val = result.stdout.strip()
                                if val:
                                    target = mapping.get("value")
                                    # A command that echoes a token another rule already
                                    # found (`gh auth token` vs hosts.yml) is one credential.
                                    already_found = any(
                                        c.get(target) == val for c, _, _ in token_candidates
                                    )
                                    if target and not already_found:
                                        token_candidates.append(
                                            (
                                                {target: val},
                                                _sidecar_attr("credential_origin_for_provider")(
                                                    provider_id
                                                ),
                                                "exec",
                                            )
                                        )
                    except Exception:
                        logging.debug("exec credential rule failed", exc_info=True)

                # 7a. Specialized: grok CLI ~/.grok/auth.json uses OIDC-scope URL keys.
                elif rule_type == "xai_grok_cli_auth":
                    grok_home = os.environ.get("GROK_HOME") or "~/.grok"
                    candidate_paths = []
                    for p in rule.get("paths", []):
                        candidate_paths.append(
                            os.path.join(grok_home, "auth.json")
                            if p == "~/.grok/auth.json" and grok_home != "~/.grok"
                            else p
                        )
                    for path in _sidecar_attr("expand_file_rule_paths")(candidate_paths):
                        try:
                            with open(path, encoding="utf-8") as f:
                                data = json.load(f)
                            oidc_block = _grok_auth_scope_entry(data)
                            unified = is_unified_entry(data, oidc_block)
                            if oidc_block is None:
                                continue
                            candidate_tokens: dict[str, Any] = {}
                            key = oidc_block.get("key")
                            refresh_token = oidc_block.get("refresh_token")
                            if key:
                                candidate_tokens["xai_access"] = key
                            # A unified login's refresh token never leaves the machine.
                            if refresh_token and not unified:
                                candidate_tokens["xai_refresh"] = refresh_token
                            identity = _grok_account_identity(data)
                            if identity:
                                candidate_tokens["account_id"] = identity
                            first = oidc_block.get("first_name") or ""
                            last = oidc_block.get("last_name") or ""
                            label = f"{first} {last}".strip()
                            if label:
                                candidate_tokens["account_label"] = label
                            # Grok quota collection requires an access bearer; a
                            # refresh-only or identity-only entry is not usable.
                            if candidate_tokens.get("xai_access"):
                                token_candidates.append(
                                    (
                                        candidate_tokens,
                                        grok_credential_origin(path, unified, candidate_tokens),
                                        "file",
                                    )
                                )
                                logging.info(
                                    f"  [{provider_id}] grok CLI auth.json matched: {path}"
                                )
                        except Exception as exc:
                            logging.debug(
                                "xai grok CLI auth.json extraction failed for %s: %s", path, exc
                            )

                # 8. Specialized: Claude Statusline
                elif rule_type == "file_json_statusline":
                    for path in _sidecar_attr("expand_file_rule_paths")(rule.get("paths", [])):
                        if path.exists():
                            try:
                                # Freshness check (5 minutes)
                                mtime = os.path.getmtime(path)
                                if (time.time() - mtime) > 300:
                                    continue

                                with open(path) as f:
                                    data = json.load(f)

                                email = _sidecar_attr("discover_anthropic_oauth_email")(
                                    path.parent / ".credentials.json"
                                )
                                name_map = {
                                    "five_hour": "Session Window",
                                    "seven_day": "Weekly Window",
                                }

                                # Rate Limits
                                limits = data.get("rate_limits", {})
                                for key, info in limits.items():
                                    u_type = name_map.get(key, key.replace("_", " ").title())
                                    pct_used = float(info.get("used_percentage", 0.0))
                                    reset_ts = info.get("resets_at")
                                    results.append(
                                        {
                                            "service_name": f"Claude ({u_type})",
                                            "icon": icon,
                                            "remaining": f"{(100 - pct_used):.1f}%",
                                            "unit": "capacity",
                                            "reset": str(datetime.datetime.fromtimestamp(reset_ts))
                                            if reset_ts
                                            else "—",
                                            "health": "good" if pct_used < 70 else "warning",
                                            "pace": "Active",
                                            "detail": f"{pct_used:.1f}% used [Sidecar]",
                                            "data_source": "local",
                                            "account_id": email or None,
                                            "account_label": email or None,
                                            "metadata": {"used": pct_used, "resets_at": reset_ts},
                                        }
                                    )

                            except Exception:
                                logging.debug("Statusline file rule failed", exc_info=True)

        if browser_tokens:
            token_candidates.append((browser_tokens, f"cookie:{provider_id}/session", "cookie"))
            # Some providers expose the same cookie through an environment
            # variable and browser storage. Keep the browser value as the
            # single candidate for that credential field so it cannot be
            # pushed twice with conflicting account hints.
            token_candidates = [
                candidate
                for candidate in token_candidates
                if not (
                    candidate[2] == "env"
                    and candidate[0]
                    and candidate[0].keys() <= browser_tokens.keys()
                )
            ]

        # Cookie fragments may combine only within one browser/profile source.
        merged_candidates: list[tuple[dict[str, Any], str, str]] = []
        for candidate_tokens, origin, kind in token_candidates:
            match = (
                next((item for item in merged_candidates if item[1:] == (origin, kind)), None)
                if kind == "cookie" and provider_id not in {"anthropic", "anthropic_console"}
                else None
            )
            if match is not None:
                match[0].update(candidate_tokens)
            else:
                merged_candidates.append((candidate_tokens, origin, kind))
        token_candidates = merged_candidates

        # Convert antigravity's raw ISO8601 token.expiry into expiry_date (ms
        # epoch, matching gemini's oauth_creds.json convention) so the server's
        # token_cache._is_staler can compare freshness. Without this, agy's
        # opaque access token carries no exp signal at all, so an expired local
        # token from one sidecar silently clobbers a valid one pushed by
        # another (see docs/plans — the "app shows 55%, agy shows 0%" incident).
        # If the local agy session has actually lapsed, don't push the dead
        # credential at all: agy owns its own refresh cycle (no client_id in
        # the file for Runway to refresh with), so pushing it would just keep
        # re-poisoning the shared cache entry every cycle until the user re-runs
        # agy. Let a sidecar with a live agy session keep serving quota instead.
        for tokens, origin, candidate_kind in token_candidates:
            source_id = (
                source_for_origin(provider_id, origin) if platform.system() == "Darwin" else None
            )
            ticket = tickets.get(source_id) if source_id else None
            if source_id and not consent.POLICY.current(ticket):
                continue
            if provider_id == "antigravity" and tokens.get("_raw_expiry"):
                raw_expiry = tokens.pop("_raw_expiry")
                try:
                    expiry_dt = datetime.datetime.fromisoformat(
                        str(raw_expiry).replace("Z", "+00:00")
                    )
                    if expiry_dt.timestamp() < time.time():
                        logging.warning(
                            f"  [{provider_id}] local token expired — "
                            "not pushing (run `agy models` to refresh, or start the "
                            "sidecar with --keep-alive)"
                        )
                        tokens.pop("oauth_token", None)
                        tokens.pop("refresh_token", None)
                    else:
                        from scripts.sidecar_pkg.keep_alive import is_enabled

                        seconds_left = expiry_dt.timestamp() - time.time()
                        if not is_enabled(provider_id) and seconds_left <= _sidecar_attr(
                            "_AG_PRE_EXPIRY_WARNING_SECONDS"
                        ):
                            logging.warning(
                                f"  [{provider_id}] local token expires at its reported deadline "
                                f"(within {_sidecar_attr('_AG_PRE_EXPIRY_WARNING_SECONDS') // 60} min) — "
                                "run `agy models` to renew, or start "
                                "the sidecar with --keep-alive"
                            )
                        tokens["expiry_date"] = str(int(expiry_dt.timestamp() * 1000))
                except (ValueError, TypeError):
                    logging.debug(f"  [{provider_id}] could not parse token expiry")

            if provider_id == "antigravity" and tokens and not tokens.get("account_id"):
                tokens["account_id"] = _sidecar_attr("_ag_account_email")()
            if provider_id == "antigravity" and tokens:
                # The Code Assist API gates *which quota pools* it serves on the
                # User-Agent's version, and the server cannot see the CLI — only
                # this host can. Report the installed agy version with the token
                # so the collector builds its User-Agent from the real CLI
                # instead of a value that goes stale (#687).
                from scripts.sidecar_pkg.agy_version import installed_version

                agy_version = installed_version()
                if agy_version:
                    tokens["agy_version"] = agy_version
            if provider_id == "chatgpt" and candidate_kind == "file" and tokens:
                codex_identity = _sidecar_attr("_decode_id_token_email")(
                    tokens.get("id_token", "")
                ) or _sidecar_attr("_decode_id_token_email")(tokens.get("oauth_token", ""))
                if not codex_identity:
                    mapped_account_id = str(tokens.get("account_id", ""))
                    codex_identity = mapped_account_id if "@" in mapped_account_id else "default"
                tokens["account_id"] = codex_identity
            elif provider_id == "chatgpt" and candidate_kind == "env" and tokens:
                # CHATGPT_OAUTH_TOKEN is an OpenAI access JWT: read its email claim, or
                # leave the identity unset so the server verifies it.
                env_identity = _sidecar_attr("_decode_id_token_email")(
                    tokens.get("oauth_token", "")
                )
                if env_identity:
                    tokens["account_id"] = env_identity
            if tokens and not tokens.get("account_id"):
                cli_identity: str = ""
                if provider_id == "gemini" and candidate_kind == "file":
                    cli_identity = (
                        _sidecar_attr("_decode_id_token_email")(tokens.get("id_token", "")) or ""
                    )
                if cli_identity and cli_identity != "default":
                    tokens["account_id"] = cli_identity
            # Explicit host-level identity for the OpenCode CLI credential
            # (#347 T2). The operator sets OPENCODE_ACCOUNT_LABEL to say which
            # Runway account this machine's CLI key belongs to; it is the
            # same variable the events path (_opencode_account_email) and the
            # sqlite quota cards already honor, so cards and events for one
            # host land on the same account.
            if provider_id == "opencode" and tokens and not tokens.get("account_id"):
                opencode_env_label = os.getenv("OPENCODE_ACCOUNT_LABEL")
                if opencode_env_label:
                    tokens["account_id"] = opencode_env_label
            if (
                provider_id == "xai"
                and tokens
                and tokens.get("xai_access")
                and not tokens.get("expiry_date")
            ):
                try:
                    import binascii

                    from app.core.utils import IdentityExtractor

                    payload = IdentityExtractor.extract_jwt_payload(tokens["xai_access"])
                    exp = payload.get("exp")
                    if exp is not None:
                        tokens["expiry_date"] = str(int(float(exp) * 1000))
                        from scripts.sidecar_pkg.keep_alive import is_enabled

                        if is_cursor_token(tokens["xai_access"]):
                            if float(exp) <= time.time():
                                logging.warning(
                                    f"  [{provider_id}] unified login expired — run `grok login`"
                                )
                        elif float(exp) <= time.time() and not is_enabled(provider_id):
                            logging.warning(
                                f"  [{provider_id}] local login expired — it renews when the "
                                "CLI next runs, or start the sidecar with --keep-alive"
                            )
                except (
                    ValueError,
                    KeyError,
                    binascii.Error,
                    json.JSONDecodeError,
                    TypeError,
                ) as exc:
                    logging.debug("Failed to extract JWT expiry from xai_access: %s", exc)
            if (
                provider_id == "anthropic"
                and tokens
                and tokens.get("refresh_token")
                and tokens.get("expiry_date")
            ):
                # Nudge only; never withhold the token (the server's identity verification and
                # its renewal-wait reason rely on the refresh token still being pushed).
                from scripts.sidecar_pkg.keep_alive import is_enabled

                try:
                    expired = float(tokens["expiry_date"]) / 1000 <= time.time()
                except (TypeError, ValueError):
                    expired = False
                if expired and not is_enabled(provider_id):
                    logging.warning(
                        f"  [{provider_id}] local login expired — it renews when Claude Code "
                        "next runs, or start the sidecar with --keep-alive"
                    )
            if (
                provider_id == "chatgpt"
                and candidate_kind == "file"
                and tokens
                and tokens.get("refresh_token")
                and tokens.get("oauth_token")
            ):
                # Nudge only; the token is still pushed (see the Claude note above).
                from app.core.utils import IdentityExtractor
                from scripts.sidecar_pkg.keep_alive import is_enabled

                exp = IdentityExtractor.extract_jwt_payload(tokens["oauth_token"]).get("exp")
                try:
                    expired = exp is not None and float(exp) <= time.time()
                except (TypeError, ValueError):
                    expired = False
                if expired and not is_enabled(provider_id):
                    logging.warning(
                        f"  [{provider_id}] local login expired — it renews when Codex "
                        "next runs, or start the sidecar with --keep-alive"
                    )
            if tokens and tokens.get("account_id"):
                from scripts.sidecar_pkg.identity import canonical_account_id

                tokens["account_id"] = canonical_account_id(tokens["account_id"])
            if tokens:
                logging.info(f"  [{provider_id}] credential fields extracted: {len(tokens)}")
                if candidate_kind == "cookie":
                    unit = "cookie"
                    data_source = "web"
                elif "api_key" in tokens:
                    unit = "api_key"
                    data_source = "api"
                else:
                    unit = "oauth"
                    data_source = "api"
                from scripts.sidecar_pkg.identity import (
                    keyed_credential_origin,
                    split_keyed_origin,
                )

                local_account_id = tokens.get("account_id")
                source_identity_strong = bool(local_account_id and local_account_id != "default")
                # Per-profile cookie sources must not inherit a tag from another
                # profile: always for the Console, on macOS for the subscription too.
                strict_cookie_identity = candidate_kind == "cookie" and (
                    provider_id == "anthropic_console"
                    or (provider_id == "anthropic" and platform.system() == "Darwin")
                )
                accepts_legacy_provider_hint = (
                    not strict_cookie_identity
                    and candidate_kind != "claude_oauth"
                    and (
                        provider_id not in {"chatgpt", "anthropic"}
                        or (candidate_kind in {"file", "keychain"})
                    )
                )
                # Credential-identity cascade for the token card (#347),
                # most specific first:
                #   1. the origin this sidecar reported — key-scoped, so an
                #      operator tag written against this exact credential,
                #   2. a fingerprint-keyed hint the server derived from a
                #      key the operator pasted into provider_configs (the
                #      server can build this key without knowing our paths).
                #      Still keyed to this exact credential, so it outranks
                #      the path-only tag below — evidence beats the inheritable
                #      legacy origin,
                #   3. the plain rule origin — tags written before origins
                #      were fingerprinted keep working, but they are path-
                #      scoped and therefore inheritable across hosts and
                #      rotations (the debt the docs tell operators to clear),
                #   4. the single-account auto-hint — gated on local state
                #      not contradicting it, so a credential whose CLI state
                #      disagrees never inherits another account's identity.
                # Anything still unresolved blocks and surfaces as Untagged.
                base_origin, fingerprint = split_keyed_origin(origin)
                # An entry-scoped suffix names one of several accounts in a file: a
                # tag on the plain origin must not reach any of them (steps 2 and 3).
                if is_entry_keyed_origin(provider_id, origin):
                    fingerprint = None
                hint_account_id = provider_hints.get(origin)
                if hint_account_id is not None:
                    source_identity_strong = True
                if hint_account_id is None and fingerprint is not None:
                    hint_account_id = provider_hints.get(
                        keyed_credential_origin(
                            _sidecar_attr("credential_origin_for_provider")(provider_id),
                            fingerprint,
                        )
                    )
                    source_identity_strong = source_identity_strong or hint_account_id is not None
                if (
                    hint_account_id is None
                    and fingerprint is not None
                    and not strict_cookie_identity
                ):
                    hint_account_id = provider_hints.get(base_origin)
                    source_identity_strong = source_identity_strong or hint_account_id is not None
                if hint_account_id is None and accepts_legacy_provider_hint:
                    provider_hint = provider_hints.get(
                        _sidecar_attr("credential_origin_for_provider")(provider_id)
                    )
                    if provider_hint is not None:
                        fallback_allowed = True
                        if provider_id == "opencode":
                            # Ambiguity is an instruction to be explicit, not a
                            # licence to fall back on the provider-wide hint: the
                            # key on disk is not the account the CLI says is
                            # active, so associating it with whatever single
                            # account the server has configured would be the
                            # guess #347 exists to prevent. The key-scoped origin
                            # (step 1 above) still resolves it once tagged, and
                            # events keep consulting the provider-wide origin
                            # independently of this gate. Only paid for when a
                            # hint is actually on offer — the common case has
                            # none, and the warning would be noise.
                            binding = _sidecar_attr("_opencode_local_key_binding")(
                                tokens.get("api_key"), auth_origin=base_origin
                            )
                            fallback_allowed = binding != "ambiguous"
                            if not fallback_allowed:
                                logging.warning(
                                    f"  [{provider_id}] provider-wide account hint withheld "
                                    "— account.json's active record does not "
                                    "hold this key; tag this key-scoped origin explicitly in "
                                    "Untagged Credentials instead."
                                )
                        if fallback_allowed:
                            hint_account_id = provider_hint
                if local_account_id == "default" and hint_account_id is not None:
                    local_account_id = None
                if local_account_id is not None:
                    resolved_account_id = local_account_id
                elif hint_account_id is not None:
                    resolved_account_id = hint_account_id
                    tokens["account_id"] = hint_account_id
                    logging.info(f"  [{provider_id}] token card stamped via server hint")
                else:
                    resolved_account_id = None
                # A unified Grok login without an account is verified by the server too.
                # Other xAI tokens are not: nothing there can name their account.
                server_verifiable = provider_id in _sidecar_attr("_SERVER_IDENTITY_PROVIDERS") or (
                    provider_id == "xai" and is_cursor_token(tokens.get("xai_access"))
                )
                if resolved_account_id is None or not source_identity_strong:
                    blocked_entry = {"provider_id": provider_id, "credential_origin": origin}
                    if server_verifiable:
                        if provider_id not in _sidecar_attr("_SERVER_IDENTITY_PROVIDERS"):
                            # The server infers "withheld" from a missing reason here.
                            blocked_entry["reason"] = "identity_pending"
                        logging.warning(
                            f"  [{provider_id}] token card blocked — "
                            "no strong identity resolved; sharing only for exact-source "
                            "server identity verification."
                        )
                    else:
                        logging.warning(
                            f"  [{provider_id}] credential origin reported without sending "
                            "its token; configure an account before server-side quota "
                            "collection is available."
                        )
                        # Tells the server this origin's quota will not collect until it is
                        # assigned an account (the dashboard warns about it).
                        blocked_entry["reason"] = "token_withheld"
                    blocked_origins.append(blocked_entry)
                identity_pending = not bool(resolved_account_id and source_identity_strong)
                if (
                    provider_id == "anthropic"
                    and candidate_kind in {"file", "keychain"}
                    and tokens.get("oauth_token")
                    and not identity_pending
                ):
                    # Let the server check this claimed email against configured
                    # accounts. Unmatched credentials remain assignable in Fleet.
                    blocked_origins.append(
                        {
                            "provider_id": provider_id,
                            "credential_origin": origin,
                            "account_id": str(resolved_account_id),
                        }
                    )
                if identity_pending:
                    # Do not let a default sentinel or an inheritable
                    # provider-wide hint pick the server cache account. The
                    # server stores this only in the source-pinned pending
                    # bucket until that exact source proves its identity. For
                    # providers without an exact-source server verifier, only
                    # the credential origin is reported: no token is shipped,
                    # so the operator must configure an account before the
                    # server can show quota for that credential.
                    tokens.pop("account_id", None)
                    tokens.pop("account_label", None)
                if not identity_pending or server_verifiable:
                    results.append(
                        {
                            "service_name": name,
                            "icon": icon,
                            "remaining": "Token",
                            "unit": unit,
                            "reset": "—",
                            "health": "good",
                            "pace": "Token",
                            "detail": "[Token Extracted] [Sidecar]",
                            "data_source": data_source,
                            "account_id": None if identity_pending else resolved_account_id,
                            "account_label": tokens.get("account_label"),
                            "metadata": {
                                **tokens,
                                **({"keychain_consent": consent.stamp(ticket)} if ticket else {}),
                                "provider_id": provider_id,
                                "credential_origin": origin,
                                "identity_pending": identity_pending,
                            },
                        }
                    )

        return results, blocked_origins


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


def _grok_auth_scope_entry(data: Any) -> dict[str, Any] | None:
    """Select the Grok login entry used by both cards and events."""
    return grok_login_entry(data)


def _grok_account_identity(data: Any | None = None) -> str | None:
    """Return email, then user ID, from Grok CLI's selected login.

    A unified login is named by its email only: its user id is not the account.
    """
    try:
        if data is None:
            grok_home = os.environ.get("GROK_HOME") or "~/.grok"
            auth_path = Path(os.path.expanduser(os.path.join(grok_home, "auth.json")))
            if not auth_path.exists():
                return None
            with auth_path.open(encoding="utf-8") as f:
                data = json.load(f)
        entry = _grok_auth_scope_entry(data)
        if entry is None:
            return None
        identity = entry.get("email")
        if not identity and not is_unified_entry(data, entry):
            identity = entry.get("user_id")
        return str(identity).strip() if identity else None
    except (OSError, json.JSONDecodeError, TypeError, ValueError):
        return None


def _discover_grok_updates_paths() -> list[Path]:
    """Return Grok CLI ``updates.jsonl`` files under the configured home."""
    grok_home = os.environ.get("GROK_HOME") or "~/.grok"
    sessions_dir = Path(os.path.expanduser(os.path.join(grok_home, "sessions")))
    if not sessions_dir.is_dir():
        return []
    return list(sessions_dir.rglob("updates.jsonl"))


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
