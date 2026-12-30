"""Candidate post-processing for the sidecar's generic collector.

Turns extracted credential candidates into metric cards and blocked-origin
entries: browser/env candidate reconciliation, cookie fragment merging, consent
gating, per-provider annotation hooks, canonical account ids, the identity
cascade and the silent-listener block guard.

Consent gating and ``blocked_origins`` behavior are subtle; characterization
tests in ``tests/unit/test_sidecar_collect_provider.py`` pin them.
"""

from __future__ import annotations

import logging
from typing import Any

from scripts.sidecar_pkg.identity import (
    canonical_account_id,
    is_entry_keyed_origin,
    keyed_credential_origin,
    split_keyed_origin,
)
from scripts.sidecar_pkg.offline_queue import _FacadeAttr, _sidecar_attr
from scripts.sidecar_pkg.provider_hooks import Candidate, ProviderHooks

platform = _FacadeAttr("platform")


def finalize_candidates(
    provider_id: str,
    *,
    name: str,
    icon: str,
    provider_hints: dict[str, str],
    token_candidates: list[tuple[dict[str, Any], str, str]],
    browser_tokens: dict[str, Any],
    results: list[dict[str, Any]],
    hooks: ProviderHooks,
    tickets: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    """Merge, annotate and gate candidates into ``(results, blocked_origins)``."""
    from scripts.sidecar_pkg import source_consent as consent
    from scripts.sidecar_pkg.source_catalog import source_for_origin

    blocked_origins: list[dict[str, str]] = []
    if browser_tokens:
        token_candidates.append((browser_tokens, f"cookie:{provider_id}/session", "cookie"))
        # Some providers expose the same cookie through an environment variable
        # and browser storage. Keep the browser value as the single candidate for
        # that credential field so it cannot be pushed twice with conflicting
        # account hints.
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
            if kind == "cookie" and hooks.merge_cookie_fragments
            else None
        )
        if match is not None:
            match[0].update(candidate_tokens)
        else:
            merged_candidates.append((candidate_tokens, origin, kind))
    token_candidates = merged_candidates

    for tokens, origin, candidate_kind in token_candidates:
        source_id = (
            source_for_origin(provider_id, origin) if platform.system() == "Darwin" else None
        )
        ticket = tickets.get(source_id) if source_id else None
        if source_id and not consent.POLICY.current(ticket):
            continue

        candidate = Candidate(
            provider_id=provider_id, tokens=tokens, origin=origin, kind=candidate_kind
        )
        if hooks.annotate is not None:
            hooks.annotate(candidate)

        if tokens and tokens.get("account_id"):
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

            local_account_id = tokens.get("account_id")
            source_identity_strong = bool(local_account_id and local_account_id != "default")
            # Per-profile cookie sources must not inherit a tag from another
            # profile: always for the Console, on macOS for the subscription too.
            strict_cookie_identity = (
                hooks.strict_cookie_identity(candidate)
                if hooks.strict_cookie_identity is not None
                else False
            )
            accepts_legacy_provider_hint = (
                not strict_cookie_identity
                and candidate_kind != "claude_oauth"
                and (hooks.legacy_hint_kinds is None or candidate_kind in hooks.legacy_hint_kinds)
            )
            # Credential-identity cascade for the token card (#347), most
            # specific first:
            #   1. the origin this sidecar reported — key-scoped, so an operator
            #      tag written against this exact credential,
            #   2. a fingerprint-keyed hint the server derived from a key the
            #      operator pasted into provider_configs (the server can build
            #      this key without knowing our paths). Still keyed to this exact
            #      credential, so it outranks the path-only tag below — evidence
            #      beats the inheritable legacy origin,
            #   3. the plain rule origin — tags written before origins were
            #      fingerprinted keep working, but they are path-scoped and
            #      therefore inheritable across hosts and rotations (the debt the
            #      docs tell operators to clear),
            #   4. the single-account auto-hint — gated on local state not
            #      contradicting it, so a credential whose CLI state disagrees
            #      never inherits another account's identity.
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
            if hint_account_id is None and fingerprint is not None and not strict_cookie_identity:
                hint_account_id = provider_hints.get(base_origin)
                source_identity_strong = source_identity_strong or hint_account_id is not None
            if hint_account_id is None and accepts_legacy_provider_hint:
                provider_hint = provider_hints.get(
                    _sidecar_attr("credential_origin_for_provider")(provider_id)
                )
                if provider_hint is not None:
                    fallback_allowed = True
                    if hooks.allow_legacy_provider_hint is not None:
                        fallback_allowed = hooks.allow_legacy_provider_hint(candidate, base_origin)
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

            server_providers = _sidecar_attr("_SERVER_IDENTITY_PROVIDERS")
            server_verifiable = provider_id in server_providers or (
                hooks.server_verifiable is not None and hooks.server_verifiable(candidate)
            )
            if resolved_account_id is None or not source_identity_strong:
                blocked_entry = {"provider_id": provider_id, "credential_origin": origin}
                if server_verifiable:
                    if provider_id not in server_providers:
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
                    # Tells the server this origin's quota will not collect until
                    # it is assigned an account (the dashboard warns about it).
                    blocked_entry["reason"] = "token_withheld"
                blocked_origins.append(blocked_entry)
            identity_pending = not bool(resolved_account_id and source_identity_strong)
            if hooks.claimed_account_entry is not None:
                claimed_entry = hooks.claimed_account_entry(
                    candidate, resolved_account_id, identity_pending
                )
                if claimed_entry is not None:
                    blocked_origins.append(claimed_entry)
            if identity_pending:
                # Do not let a default sentinel or an inheritable provider-wide
                # hint pick the server cache account. The server stores this only
                # in the source-pinned pending bucket until that exact source
                # proves its identity. For providers without an exact-source
                # server verifier, only the credential origin is reported: no
                # token is shipped, so the operator must configure an account
                # before the server can show quota for that credential.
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
