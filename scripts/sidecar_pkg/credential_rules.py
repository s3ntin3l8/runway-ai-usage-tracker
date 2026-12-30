"""Per-rule credential extraction handlers for the sidecar's generic collector.

Each rule type (``env``, ``file``, keychain stores, browser cookies, command
execution and the provider-specific statusline/Grok formats) is one handler
registered in ``RULE_HANDLERS``. ``GenericCollector.collect_provider`` walks the
provider's rules, enters ``source_consent.rule_scope`` once per rule, and
dispatches to the handler for ``rule["type"]``. Provider quirks are applied by
the hooks registry in ``provider_hooks``, not by branching on provider ids here.

Helpers and mutable state still owned by ``sidecar`` are read back through the
facade so tests that patch ``sidecar.<name>`` still intercept.
"""

from __future__ import annotations

import datetime
import json
import logging
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from scripts.sidecar_pkg.entry_credentials import (
    entry_candidates,
    entry_origin,
    windows_entry_candidates,
)
from scripts.sidecar_pkg.grok_login import (
    grok_credential_origin,
    grok_login_entry,
    is_unified_entry,
)
from scripts.sidecar_pkg.offline_queue import _FacadeAttr, _sidecar_attr
from scripts.sidecar_pkg.opencode_credentials import load_auth_view

if TYPE_CHECKING:
    from scripts.sidecar_pkg.provider_hooks import ProviderHooks

__all__ = [
    "RULE_HANDLERS",
    "RuleContext",
    "_grok_account_identity",
    "_grok_auth_scope_entry",
    "get_nested",
]

os = _FacadeAttr("os")
platform = _FacadeAttr("platform")


@dataclass
class RuleContext:
    """State a rule handler may read or extend for one provider rule."""

    provider_id: str
    icon: str
    rule: dict[str, Any]
    mapping: dict[str, Any]
    token_candidates: list[tuple[dict[str, Any], str, str]]
    browser_tokens: dict[str, Any]
    results: list[dict[str, Any]]
    hooks: ProviderHooks


def get_nested(data: Any, key_path: str) -> Any:
    """Get nested value from dict using dot notation or list of keys.
    Supports fallback syntax using '|' (e.g. 'pathA|pathB').
    """
    if isinstance(key_path, str) and "|" in key_path:
        for path in key_path.split("|"):
            val = get_nested(data, path)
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
                found = data[key] if last else get_nested(data[key], rest)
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
            found = get_nested(data[head], rest)
            if found is not None:
                return found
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


def _handle_env(ctx: RuleContext) -> None:
    val = os.getenv(ctx.rule.get("variable"))
    if val:
        target: Any = ctx.mapping.get("value")
        # GITHUB_TOKEN and GH_TOKEN set to one value are one credential.
        already_found = any(c.get(target) == val for c, _, _ in ctx.token_candidates)
        if target and not already_found:
            env_candidate = {target: val}
            ctx.token_candidates.append(
                (
                    env_candidate,
                    _sidecar_attr("fingerprinted_credential_origin")(
                        f"env:{ctx.rule.get('variable')}", ctx.provider_id, env_candidate
                    ),
                    "env",
                )
            )


def _handle_file(ctx: RuleContext) -> None:
    # expand_file_rule_paths resolves plain paths exactly and expands glob
    # patterns (e.g. kimi-cli's per-install kimi-code-env-<hash>.json), freshest
    # match last. Per rule on purpose: two rules may map one file differently.
    seen_files: set[str] = set()
    for path, v2_db in _sidecar_attr("_file_rule_paths_with_opencode_v2")(
        ctx.rule.get("paths", [])
    ):
        # Distinct spellings of one file (`~/.config/gh` vs the platform config
        # dir) must yield a single candidate.
        try:
            real = str(Path(path).resolve())
        except OSError:
            real = str(path)
        if real in seen_files:
            continue
        seen_files.add(real)
        try:
            fmt = ctx.rule.get("format", "json")
            if v2_db is not None:
                # opencode v2 keeps credentials in its database and never reads
                # auth.json again; the file (if any) is a stale leftover. The
                # view has the legacy shape, so the mapping is unchanged.
                data = load_auth_view(v2_db)
                if data is None:
                    continue
            else:
                # JSONC (the Copilot CLI's config.json carries // header lines)
                # may start with a BOM on Windows.
                with open(path, encoding="utf-8-sig" if fmt == "jsonc" else None) as f:
                    if fmt == "yaml":
                        data = _sidecar_attr("parse_simple_yaml")(f.read())
                    elif fmt == "jsonc":
                        data = json.loads(_sidecar_attr("_strip_jsonc")(f.read()))
                    else:
                        data = json.load(f)

            candidate_tokens: dict[str, Any] = {}
            for key_path, target in ctx.mapping.items():
                val = get_nested(data, key_path)
                if val:
                    candidate_tokens[target] = val
            if ctx.hooks.adjust_file_tokens is not None:
                ctx.hooks.adjust_file_tokens(Path(path), data, candidate_tokens)
            # ``every_entry``: each matching entry is its own credential, scoped
            # by its key once the file holds more than one.
            found: list[tuple[str | None, dict[str, Any]]] = (
                list(entry_candidates(data, ctx.mapping))
                if ctx.rule.get("every_entry")
                else [(None, candidate_tokens)]
                if candidate_tokens
                else []
            )
            for entry_key, tokens in found:
                # Two entries or files can hold one token (copilot's apps.json
                # and the older hosts.json, or gh's hosts.yml): one credential.
                duplicate_key = tokens.get("api_key")
                if duplicate_key and any(
                    c.get("api_key") == duplicate_key for c, _, _ in ctx.token_candidates
                ):
                    continue
                origin = _sidecar_attr("fingerprinted_credential_origin")(
                    f"path:{Path(path).resolve()}", ctx.provider_id, tokens
                )
                if entry_key is not None and len(found) > 1:
                    origin = entry_origin(origin, entry_key)
                ctx.token_candidates.append((tokens, origin, "file"))
                logging.info(f"  [{ctx.provider_id}] token file matched: {path}")
            if not found and not ctx.rule.get("keyless_ok"):
                # A readable file with none of the mapped keys fails silently (a
                # logged-out CLI, a moved token). Say so once per file; key names
                # only, never values. ``keyless_ok`` rules point at files that
                # normally hold no token (e.g. keychain users).
                _sidecar_attr("_log_keyless_file_once")(ctx.provider_id, str(path))
        except Exception as e:
            logging.debug(f"Error reading file {path}: {e}")


def _handle_claude_desktop_oauth(ctx: RuleContext) -> None:
    if platform.system() != "Darwin":
        return
    from scripts.sidecar_pkg.claude_desktop import read_oauth_candidates

    ctx.token_candidates.extend(
        (tokens, origin, "claude_oauth")
        for tokens, origin in read_oauth_candidates(
            Path.home() / "Library/Application Support/Claude/config.json"
        )
    )


def _handle_claude_code_keychain(ctx: RuleContext) -> None:
    if platform.system() != "Darwin":
        return
    from scripts.sidecar_pkg.claude_code_keychain import read_candidates

    ctx.token_candidates.extend(
        (tokens, origin, "claude_oauth")
        for tokens, origin in read_candidates(
            _sidecar_attr("local_keychain_login_dirs")(),
            ctx.mapping,
        )
    )


def _handle_keychain(ctx: RuleContext) -> None:
    if platform.system() != "Darwin":
        return
    try:
        from scripts.sidecar_pkg.keychain_client import registry_group
        from scripts.sidecar_pkg.macos_keychain_store import read_secret

        service_name: Any = ctx.rule.get("service_name")
        account_name: Any = ctx.rule.get("account")
        raw_bytes = read_secret(
            service_name,
            account_name,
            group=registry_group(str(service_name)),
        )
        if raw_bytes is not None:
            raw = raw_bytes.decode().strip()
            fmt = ctx.rule.get("format", "raw")
            data = None
            if fmt == "json":
                data = json.loads(raw)
            elif fmt == "keyring_json":
                from scripts.sidecar_pkg.keyring_value import decode_document

                data = decode_document(raw)
            candidate_tokens: dict[str, Any] = {}
            if data is not None:
                for key_path, target in ctx.mapping.items():
                    val = get_nested(data, key_path)
                    if val:
                        candidate_tokens[target] = val
                if ctx.hooks.adjust_keychain_tokens is not None:
                    ctx.hooks.adjust_keychain_tokens(data, candidate_tokens)
            elif fmt not in ("json", "keyring_json"):
                # The plain-text format: the stored value is the secret itself.
                # An envelope format never falls through here - a payload we
                # cannot decode must not be pushed as if it were the credential.
                target = ctx.mapping.get("value")
                if target:
                    candidate_tokens = {target: raw}
            if candidate_tokens:
                service = ctx.rule.get("service_name", "")
                account = ctx.rule.get("account")
                origin = f"keychain:{service}:{account}" if account else f"keychain:{service}"
                ctx.token_candidates.append((candidate_tokens, origin, "keychain"))
    except Exception:
        logging.debug("Keychain credential unavailable")


def _handle_windows_credential(ctx: RuleContext) -> None:
    if platform.system() != "Windows":
        return
    if "target_prefix" in ctx.rule:
        target = ctx.mapping.get("value")
        suffix = ctx.rule.get("target_suffix")
        if target and suffix:
            matches = windows_entry_candidates(
                ctx.rule["target_prefix"],
                suffix,
                target,
                {c[target] for c, _, _ in ctx.token_candidates if c.get(target)},
            )
            ctx.token_candidates.extend((tokens, origin, "keychain") for tokens, origin in matches)
        return
    val = _sidecar_attr("get_windows_credential")(ctx.rule.get("target"))
    if val:
        target = ctx.mapping.get("value")
        if target:
            ctx.token_candidates.append(
                ({target: val}, f"keychain:{ctx.rule.get('target')}", "keychain")
            )


def _handle_windows_credential_json(ctx: RuleContext) -> None:
    if platform.system() != "Windows":
        return
    # Some CLIs store a whole token bundle as JSON in the Credential Manager
    # (agy does: its OAuth token lives under the target "gemini:antigravity").
    # The bundle is read fresh - no cache - so a token agy just renewed is
    # picked up on the next cycle.
    from scripts.sidecar_pkg.wincred import read_json_credential

    credential_target: Any = ctx.rule.get("target")
    document = read_json_credential(credential_target)
    if document:
        candidate_tokens: dict[str, Any] = {}
        for key_path, target in ctx.mapping.items():
            val = get_nested(document, key_path)
            if val:
                candidate_tokens[target] = val
        if candidate_tokens:
            ctx.token_candidates.append(
                (
                    candidate_tokens,
                    f"keychain:{ctx.rule.get('target')}",
                    "keychain",
                )
            )
            logging.info(
                f"  [{ctx.provider_id}] Credential Manager entry matched: {ctx.rule.get('target')}"
            )


def _handle_cookie(ctx: RuleContext) -> None:
    name_to_find = ctx.rule.get("name")
    # One candidate per browser profile: on macOS for every provider, elsewhere
    # for the Console, whose profiles may be signed in to different organizations.
    if platform.system() == "Darwin" or ctx.hooks.per_profile_cookies:
        target = ctx.mapping.get("value")
        if target:
            extractor = _sidecar_attr("BrowserCookieExtractor")
            found = (
                extractor.get_macos_candidates(
                    ctx.provider_id, ctx.rule.get("domains", []), name_to_find
                )
                if platform.system() == "Darwin"
                else extractor.get_store_candidates(
                    ctx.provider_id, ctx.rule.get("domains", []), name_to_find, target
                )
            )
            for val, origin in found:
                ctx.token_candidates.append(({target: val}, origin, "cookie"))
        return
    for domain in ctx.rule.get("domains", []):
        val = _sidecar_attr("BrowserCookieExtractor").get_cookie(
            domain,
            name_to_find,
            ctx.provider_id,
            ctx.mapping.get("value"),
        )
        if val:
            target = ctx.mapping.get("value")
            if target:
                ctx.browser_tokens[target] = val
                logging.info(f"  [{ctx.provider_id}] cookie '{name_to_find}' found on {domain}")
                break


def _handle_exec(ctx: RuleContext) -> None:
    if platform.system() == "Darwin":
        # gh delegates to native credential helpers; never launch an uncontrolled
        # security requester from the scraper.
        if ctx.hooks.darwin_exec is not None:
            ctx.hooks.darwin_exec(ctx)
        return
    try:
        cmd = ctx.rule.get("command")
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
                    target: Any = ctx.mapping.get("value")
                    # A command that echoes a token another rule already found
                    # (`gh auth token` vs hosts.yml) is one credential.
                    already_found = any(c.get(target) == val for c, _, _ in ctx.token_candidates)
                    if target and not already_found:
                        ctx.token_candidates.append(
                            (
                                {target: val},
                                _sidecar_attr("credential_origin_for_provider")(ctx.provider_id),
                                "exec",
                            )
                        )
    except Exception:
        logging.debug("exec credential rule failed", exc_info=True)


def _handle_xai_grok_cli_auth(ctx: RuleContext) -> None:
    # Specialized: grok CLI ~/.grok/auth.json uses OIDC-scope URL keys.
    grok_home = os.environ.get("GROK_HOME") or "~/.grok"
    candidate_paths = []
    for p in ctx.rule.get("paths", []):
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
            # Grok quota collection requires an access bearer; a refresh-only or
            # identity-only entry is not usable.
            if candidate_tokens.get("xai_access"):
                ctx.token_candidates.append(
                    (
                        candidate_tokens,
                        grok_credential_origin(path, unified, candidate_tokens),
                        "file",
                    )
                )
                logging.info(f"  [{ctx.provider_id}] grok CLI auth.json matched: {path}")
        except Exception as exc:
            logging.debug("xai grok CLI auth.json extraction failed for %s: %s", path, exc)


def _handle_file_json_statusline(ctx: RuleContext) -> None:
    # Specialized: Claude Statusline
    for path in _sidecar_attr("expand_file_rule_paths")(ctx.rule.get("paths", [])):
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
                    ctx.results.append(
                        {
                            "service_name": f"Claude ({u_type})",
                            "icon": ctx.icon,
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


RULE_HANDLERS: dict[str, Callable[[RuleContext], None]] = {
    "env": _handle_env,
    "file": _handle_file,
    "claude_desktop_oauth": _handle_claude_desktop_oauth,
    "claude_code_keychain": _handle_claude_code_keychain,
    "keychain": _handle_keychain,
    "windows_credential": _handle_windows_credential,
    "windows_credential_json": _handle_windows_credential_json,
    "cookie": _handle_cookie,
    "exec": _handle_exec,
    "xai_grok_cli_auth": _handle_xai_grok_cli_auth,
    "file_json_statusline": _handle_file_json_statusline,
}
