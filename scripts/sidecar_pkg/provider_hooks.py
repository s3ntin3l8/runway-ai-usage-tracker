"""Per-provider credential hooks for the sidecar's generic collector.

Provider quirks used to live as ``provider_id == "..."`` branches inside the
rule loop and candidate post-processing of ``GenericCollector.collect_provider``.
They are registered here by provider id so adding a provider is a registry entry
plus its optional callbacks, not another branch in the shared pipeline.

Names read back from the ``sidecar`` facade (account discovery helpers, platform
and environment, OpenCode's local key binding) still resolve through
``_sidecar_attr`` / ``_FacadeAttr`` so tests that patch ``sidecar.<name>`` keep
intercepting.
"""

from __future__ import annotations

import datetime
import json
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from scripts.sidecar_pkg.grok_login import is_cursor_token
from scripts.sidecar_pkg.offline_queue import _FacadeAttr, _sidecar_attr

os = _FacadeAttr("os")
platform = _FacadeAttr("platform")


class DarwinExecContext(Protocol):
    """The rule-extraction state a Darwin exec hook may append candidates to."""

    mapping: dict[str, Any]
    token_candidates: list[tuple[dict[str, Any], str, str]]


@dataclass(frozen=True)
class Candidate:
    """One extracted credential candidate entering post-processing."""

    provider_id: str
    tokens: dict[str, Any]
    origin: str
    kind: str


@dataclass(frozen=True)
class ProviderHooks:
    """Optional provider-specific steps in the generic credential pipeline."""

    # Rule extraction: adjust mapped tokens from a file or keychain document.
    adjust_file_tokens: Callable[[Path, Any, dict[str, Any]], None] | None = None
    adjust_keychain_tokens: Callable[[Any, dict[str, Any]], None] | None = None
    # Cookies: one candidate per browser profile, and whether fragments merge.
    per_profile_cookies: bool = False
    merge_cookie_fragments: bool = True
    # macOS exec rules: read the credential from Keychain instead of running.
    darwin_exec: Callable[[DarwinExecContext], None] | None = None
    # Candidate post-processing quirks (identity, expiry, version, warnings).
    annotate: Callable[[Candidate], None] | None = None
    # Identity attribution policy.
    strict_cookie_identity: Callable[[Candidate], bool] | None = None
    legacy_hint_kinds: frozenset[str] | None = None
    allow_legacy_provider_hint: Callable[[Candidate, str], bool] | None = None
    server_verifiable: Callable[[Candidate], bool] | None = None
    claimed_account_entry: Callable[[Candidate, Any, bool], dict[str, str] | None] | None = None


def _kimi_file_tokens(path: Path, data: Any, candidate_tokens: dict[str, Any]) -> None:
    if candidate_tokens.get("cli_access_token"):
        device_id = _sidecar_attr("read_kimi_cli_device_id")(Path(path))
        if device_id:
            candidate_tokens["cli_device_id"] = device_id


def _anthropic_file_tokens(path: Path, data: Any, candidate_tokens: dict[str, Any]) -> None:
    if not isinstance(data, dict):
        return
    oauth_account = data.get("oauthAccount", {})
    if isinstance(oauth_account, dict):
        email = oauth_account.get("emailAddress") or oauth_account.get("email")
        if email:
            candidate_tokens["account_id"] = email
    if not candidate_tokens.get("account_id") and candidate_tokens.get("oauth_token"):
        email = _sidecar_attr("discover_anthropic_oauth_email")(Path(path))
        if email:
            candidate_tokens["account_id"] = email
    oauth_data = data.get("claudeAiOauth")
    expires_at = oauth_data.get("expiresAt") if isinstance(oauth_data, dict) else None
    if isinstance(expires_at, int | float) and expires_at > 0:
        # Anthropic stores this as milliseconds since epoch, matching
        # IdentityExtractor.exp_from_tokens.
        candidate_tokens["expiry_date"] = str(int(expires_at))


def _anthropic_keychain_tokens(data: Any, candidate_tokens: dict[str, Any]) -> None:
    if not isinstance(data, dict):
        return
    oauth_account = data.get("oauthAccount", {})
    if isinstance(oauth_account, dict):
        email = oauth_account.get("emailAddress") or oauth_account.get("email")
        if email:
            candidate_tokens["account_id"] = email


def _github_darwin_exec(ctx: DarwinExecContext) -> None:
    from scripts.sidecar_pkg import source_consent as consent

    if consent.service_ticket("gh:github.com") is None:
        return
    # gh delegates to native credential helpers; never launch an uncontrolled
    # security requester from the scraper.
    from scripts.sidecar_pkg.keychain_client import GITHUB_CLI_GROUP
    from scripts.sidecar_pkg.keyring_value import decode_envelope
    from scripts.sidecar_pkg.macos_keychain_store import KeychainError, read_secret

    try:
        raw = read_secret("gh:github.com", group=GITHUB_CLI_GROUP)
        # gh stores through go-keyring, which wraps the token in a
        # "go-keyring-base64:" envelope on macOS.
        token = decode_envelope(raw.decode()) if raw else None
        if token:
            target = ctx.mapping.get("value")
            if target:
                ctx.token_candidates.append(({target: token}, "keychain:GitHub CLI", "keychain"))
    except (KeychainError, UnicodeError):
        # Fails closed. Never log the exception: a decode error can carry secret bytes.
        logging.debug("Keychain credential unavailable")


def _antigravity_annotate(candidate: Candidate) -> None:
    provider_id = candidate.provider_id
    tokens = candidate.tokens
    # Convert antigravity's raw ISO8601 token.expiry into expiry_date (ms epoch,
    # matching gemini's oauth_creds.json convention) so the server's
    # token_cache._is_staler can compare freshness. Without this, agy's opaque
    # access token carries no exp signal at all, so an expired local token from
    # one sidecar silently clobbers a valid one pushed by another (see
    # docs/plans — the "app shows 55%, agy shows 0%" incident). If the local agy
    # session has actually lapsed, don't push the dead credential at all: agy
    # owns its own refresh cycle (no client_id in the file for Runway to refresh
    # with), so pushing it would just keep re-poisoning the shared cache entry
    # every cycle until the user re-runs agy. Let a sidecar with a live agy
    # session keep serving quota instead.
    if tokens.get("_raw_expiry"):
        raw_expiry = tokens.pop("_raw_expiry")
        try:
            expiry_dt = datetime.datetime.fromisoformat(str(raw_expiry).replace("Z", "+00:00"))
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

    if tokens and not tokens.get("account_id"):
        tokens["account_id"] = _sidecar_attr("_ag_account_email")()
    if tokens:
        # The Code Assist API gates *which quota pools* it serves on the
        # User-Agent's version, and the server cannot see the CLI — only this
        # host can. Report the installed agy version with the token so the
        # collector builds its User-Agent from the real CLI instead of a value
        # that goes stale (#687).
        from scripts.sidecar_pkg.agy_version import installed_version

        agy_version = installed_version()
        if agy_version:
            tokens["agy_version"] = agy_version


def _chatgpt_annotate(candidate: Candidate) -> None:
    provider_id = candidate.provider_id
    tokens = candidate.tokens
    if candidate.kind == "file" and tokens:
        codex_identity = _sidecar_attr("_decode_id_token_email")(
            tokens.get("id_token", "")
        ) or _sidecar_attr("_decode_id_token_email")(tokens.get("oauth_token", ""))
        if not codex_identity:
            mapped_account_id = str(tokens.get("account_id", ""))
            codex_identity = mapped_account_id if "@" in mapped_account_id else "default"
        tokens["account_id"] = codex_identity
    elif candidate.kind == "env" and tokens:
        # CHATGPT_OAUTH_TOKEN is an OpenAI access JWT: read its email claim, or
        # leave the identity unset so the server verifies it.
        env_identity = _sidecar_attr("_decode_id_token_email")(tokens.get("oauth_token", ""))
        if env_identity:
            tokens["account_id"] = env_identity
    if (
        candidate.kind == "file"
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


def _gemini_annotate(candidate: Candidate) -> None:
    tokens = candidate.tokens
    if tokens and not tokens.get("account_id"):
        cli_identity: str = ""
        if candidate.kind == "file":
            cli_identity = _sidecar_attr("_decode_id_token_email")(tokens.get("id_token", "")) or ""
        if cli_identity and cli_identity != "default":
            tokens["account_id"] = cli_identity


def _opencode_annotate(candidate: Candidate) -> None:
    tokens = candidate.tokens
    # Explicit host-level identity for the OpenCode CLI credential (#347 T2).
    # The operator sets OPENCODE_ACCOUNT_LABEL to say which Runway account this
    # machine's CLI key belongs to; it is the same variable the events path
    # (_opencode_account_email) and the sqlite quota cards already honor, so
    # cards and events for one host land on the same account.
    if tokens and not tokens.get("account_id"):
        opencode_env_label = os.getenv("OPENCODE_ACCOUNT_LABEL")
        if opencode_env_label:
            tokens["account_id"] = opencode_env_label


def _xai_annotate(candidate: Candidate) -> None:
    provider_id = candidate.provider_id
    tokens = candidate.tokens
    if tokens and tokens.get("xai_access") and not tokens.get("expiry_date"):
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


def _anthropic_annotate(candidate: Candidate) -> None:
    provider_id = candidate.provider_id
    tokens = candidate.tokens
    if tokens and tokens.get("refresh_token") and tokens.get("expiry_date"):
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


def _anthropic_strict_cookie_identity(candidate: Candidate) -> bool:
    return candidate.kind == "cookie" and platform.system() == "Darwin"


def _anthropic_console_strict_cookie_identity(candidate: Candidate) -> bool:
    return candidate.kind == "cookie"


def _opencode_allow_legacy_hint(candidate: Candidate, auth_origin: str) -> bool:
    # Ambiguity is an instruction to be explicit, not a licence to fall back on
    # the provider-wide hint: the key on disk is not the account the CLI says is
    # active, so associating it with whatever single account the server has
    # configured would be the guess #347 exists to prevent. The key-scoped
    # origin (step 1 in the identity cascade) still resolves it once tagged, and
    # events keep consulting the provider-wide origin independently of this
    # gate. Only paid for when a hint is actually on offer — the common case has
    # none, and the warning would be noise.
    binding = _sidecar_attr("_opencode_local_key_binding")(
        candidate.tokens.get("api_key"), auth_origin=auth_origin
    )
    if binding == "ambiguous":
        logging.warning(
            f"  [{candidate.provider_id}] provider-wide account hint withheld "
            "— account.json's active record does not "
            "hold this key; tag this key-scoped origin explicitly in "
            "Untagged Credentials instead."
        )
        return False
    return True


def _xai_server_verifiable(candidate: Candidate) -> bool:
    # A unified Grok login without an account is verified by the server too.
    # Other xAI tokens are not: nothing there can name their account.
    return is_cursor_token(candidate.tokens.get("xai_access"))


def _anthropic_claimed_account_entry(
    candidate: Candidate, resolved_account_id: Any, identity_pending: bool
) -> dict[str, str] | None:
    if (
        candidate.kind in {"file", "keychain"}
        and candidate.tokens.get("oauth_token")
        and not identity_pending
    ):
        # Let the server check this claimed email against configured accounts.
        # Unmatched credentials remain assignable in Fleet.
        return {
            "provider_id": candidate.provider_id,
            "credential_origin": candidate.origin,
            "account_id": str(resolved_account_id),
        }
    return None


PROVIDER_HOOKS: dict[str, ProviderHooks] = {
    "anthropic": ProviderHooks(
        adjust_file_tokens=_anthropic_file_tokens,
        adjust_keychain_tokens=_anthropic_keychain_tokens,
        merge_cookie_fragments=False,
        annotate=_anthropic_annotate,
        strict_cookie_identity=_anthropic_strict_cookie_identity,
        legacy_hint_kinds=frozenset({"file", "keychain"}),
        claimed_account_entry=_anthropic_claimed_account_entry,
    ),
    "anthropic_console": ProviderHooks(
        per_profile_cookies=True,
        merge_cookie_fragments=False,
        strict_cookie_identity=_anthropic_console_strict_cookie_identity,
    ),
    "antigravity": ProviderHooks(annotate=_antigravity_annotate),
    "chatgpt": ProviderHooks(
        annotate=_chatgpt_annotate,
        legacy_hint_kinds=frozenset({"file", "keychain"}),
    ),
    "gemini": ProviderHooks(annotate=_gemini_annotate),
    "github": ProviderHooks(darwin_exec=_github_darwin_exec),
    "kimi_coding": ProviderHooks(adjust_file_tokens=_kimi_file_tokens),
    "opencode": ProviderHooks(
        annotate=_opencode_annotate,
        allow_legacy_provider_hint=_opencode_allow_legacy_hint,
    ),
    "xai": ProviderHooks(
        annotate=_xai_annotate,
        server_verifiable=_xai_server_verifiable,
    ),
}

_DEFAULT_HOOKS = ProviderHooks()


def hooks_for(provider_id: str) -> ProviderHooks:
    """Return the registered hooks for ``provider_id``, or the defaults."""
    return PROVIDER_HOOKS.get(provider_id, _DEFAULT_HOOKS)
