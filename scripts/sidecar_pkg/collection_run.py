"""Collection-run orchestration and credential-manifest helpers for the sidecar.

Split out of ``scripts/sidecar.py``. Sidecar-owned helpers, registries, caches
and mutable state are read back through the ``offline_queue`` facade so tests
that patch ``sidecar.<name>`` still intercept.
"""

from __future__ import annotations

import json
import logging
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from scripts.sidecar_pkg import transport as server_http
from scripts.sidecar_pkg.grok_login import unresolved_unified_origin
from scripts.sidecar_pkg.offline_queue import _FacadeAttr, _sidecar_attr
from scripts.sidecar_pkg.provider_events import _directory_identity, _route_side_calls

# Names other modules read.
__all__ = [
    "CollectionResult",
    "_MAX_HINT_PROVIDERS",
    "_apply_resolved_hints",
    "_commit_session_names",
    "_credential_health_observations",
    "_discard_session_names",
    "_post_credential_manifest",
    "run_collection",
]

os = _FacadeAttr("os")
platform = _FacadeAttr("platform")


def _credential_health_observations(metrics: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return source ids, token types, and expiry only; never return token values.

    Only the ``oauth``, ``api_key``, and ``cookie`` token-card units emitted by
    the sidecar are treated as credential observations.
    Multiple unit cards for one origin are combined: token types are unioned,
    while the last card's expiry remains authoritative.
    A decoded expiry of zero is retained as the Unix epoch, marking the token
    expired rather than treating the claim as missing.
    """

    # Load shared server utilities only when manifest observations are built,
    # keeping sidecar startup independent of the server application stack.
    from app.core.utils import CREDENTIAL_VALUE_KEYS, IdentityExtractor

    found: dict[tuple[str, str], dict[str, Any]] = {}
    for card in metrics:
        if card.get("remaining") != "Token" or card.get("unit") not in (
            "oauth",
            "api_key",
            "cookie",
        ):
            continue
        metadata = card.get("metadata")
        if not isinstance(metadata, dict):
            continue
        provider_id = metadata.get("provider_id") or card.get("provider_id")
        origin = metadata.get("credential_origin")
        if not isinstance(provider_id, str) or not isinstance(origin, str):
            continue
        token_types = sorted(
            key
            for key, value in metadata.items()
            if (key in CREDENTIAL_VALUE_KEYS or key.startswith("cookie_"))
            and isinstance(value, str)
            and value
        )
        expires_at = None
        for key in ("expiry_date", "cli_expires_at", "expires_at"):
            try:
                candidate = float(metadata.get(key))
                if key == "expiry_date" and candidate > 10_000_000_000:
                    candidate /= 1000
                # An explicit zero expiry is the Unix epoch, matching JWT exp=0.
                if candidate >= 0:
                    expires_at = candidate
                    break
            except (TypeError, ValueError):
                # Malformed optional expiry metadata should not hide another
                # usable expiry field on this same credential.
                continue
        if expires_at is None:
            for key in ("id_token", "oauth_token", "cli_access_token", "access_token"):
                token = metadata.get(key)
                if not isinstance(token, str) or token.count(".") < 2:
                    continue
                expires_at = IdentityExtractor.extract_jwt_exp(token)
                if expires_at is not None:
                    break
        # Exec rules carry a fixed `provider:<id>` origin; one that yielded no
        # credential key (e.g. a metadata-only lookup) is not a credential, and
        # reporting it created an untried "Sidecar credential" row per machine.
        if not token_types and origin.startswith("provider:"):
            continue
        key_tuple = (provider_id, origin)
        observation = found.get(key_tuple)
        if observation is None:
            found[key_tuple] = {
                "provider_id": provider_id,
                "credential_origin": origin,
                "token_types": token_types,
                "expires_at": expires_at,
            }
        else:
            observation["token_types"] = sorted(set(observation["token_types"]) | set(token_types))
            observation["expires_at"] = expires_at
    return list(found.values())


# Mirrors the server's cap on the manifest's ``hint_providers`` field. The
# list is truncated here rather than allowed to exceed the cap: the server
# rejects an oversized list, and a rejected manifest takes this cycle's
# ``completed_providers`` with it — the server would then stop pruning this
# host's stale pending rows. Truncating degrades to fewer answers instead of
# failing the report. The headroom is wide (a provider per registered
# provider), so this is a guard, not a limit that is ever reached.
_MAX_HINT_PROVIDERS = 256


def _apply_resolved_hints(
    cached: dict[str, dict[str, str]], resolved: dict[str, dict[str, str]]
) -> dict[str, dict[str, str]]:
    """Replace the cached hints of the providers the server answered for.

    The server's answer for a provider is *complete* — every origin it
    resolves for that provider, and an empty map when it resolves none — so
    the bucket is replaced rather than merged into. That is what makes a
    retraction take effect: a hint the sidecar cached before the account was
    archived (or before the tag was deleted) is dropped on this cycle,
    instead of surviving until the next ``/fleet/config`` round-trip replaces
    the whole map.

    Providers the server did not answer for keep what the sidecar holds: the
    answer is not about them.

    A provider the server answered for with an *empty* map is dropped from
    the cache as well: the complete answer is empty, so the sidecar holds no
    hint for it any more. The key goes too — a surviving empty bucket would
    keep naming the provider in ``hint_providers``, re-asking for it on every
    manifest for a hint the sidecar no longer has.
    """
    merged: dict[str, dict[str, str]] = {k: dict(v) for k, v in cached.items()}
    for pid, by_origin in resolved.items():
        if not isinstance(pid, str) or not isinstance(by_origin, dict):
            continue
        filtered = {
            origin: account_id
            for origin, account_id in by_origin.items()
            if (isinstance(origin, str) and isinstance(account_id, str) and origin and account_id)
        }
        if filtered:
            merged[pid] = filtered
        else:
            merged.pop(pid, None)
    return merged


def _post_credential_manifest(
    *,
    api_url: str | None,
    api_key: str,
    sidecar_id: str,
    entries: list[dict[str, str]],
    completed_providers: list[str] | None = None,
    observations: list[dict[str, Any]] | None = None,
    hint_providers: list[str] | None = None,
    on_resolved: Callable[[dict[str, dict[str, str]]], None] | None = None,
    config: dict[str, Any] | None = None,
) -> None:
    """Send the silent-listener manifest POST (PR #288, PR #290 round-2 review).

    Gated on the same INGEST_API_KEY HMAC scheme as ``/fleet/ingest``.
    Returns ``None`` on any failure — the next cycle retries (the server
    retains the prior ``pending_credential_tags`` snapshot). The
    ``manifest`` endpoint itself returns 503 when INGEST_API_KEY is
    unset, which we just pass through silently.

    When the response is 200, the server's ``resolved`` field carries
    ``{provider_id: {credential_origin: account_id}}`` for the providers it
    answered for. The answer is *complete per provider* — a provider with no
    hints comes back as an empty map — so the caller replaces what it holds
    for those providers instead of merging into it, and drops the provider
    entirely when the answer is empty. That is how a hint the server stopped
    holding (the account was archived, the tag was deleted) is dropped on
    this cycle rather than surviving until the next ``/fleet/config``
    round-trip.

    ``hint_providers`` names the providers whose hints this sidecar holds,
    so the server answers for those too: a provider whose tag was deleted
    has no tag row left to make it a candidate, yet the sidecar may still
    be holding its hint.
    """
    if not api_url or not api_key:
        return
    # Empty entries still ship with completed_providers: that means a clean
    # provider scan found no unresolved origins and can clear stale rows. A
    # provider omitted from completed_providers is left untouched.
    from scripts.sidecar_pkg.source_protocol import filter_egress

    filtered = filter_egress(
        {
            "entries": entries,
            "observations": observations,
            "completed_providers": completed_providers,
        },
        config=config,
    )
    entries = filtered["entries"]
    observations = filtered["observations"]
    completed_providers = filtered["completed_providers"]
    body = json.dumps(
        {
            "sidecar_id": sidecar_id,
            "entries": entries,
            **(
                {"completed_providers": completed_providers}
                if completed_providers is not None
                else {}
            ),
            "observations": observations or [],
            # The providers whose hints this sidecar holds: the server answers
            # for those too, so a hint it no longer holds is dropped here.
            # Truncated to the server's cap: an oversized list is rejected
            # outright, and a rejected manifest takes this cycle's
            # completed_providers with it.
            "hint_providers": sorted(hint_providers or [])[: _sidecar_attr("_MAX_HINT_PROVIDERS")],
        }
    ).encode("utf-8")
    ts = server_http.signing_timestamp()
    url = f"{api_url.rstrip('/')}/api/v1/fleet/credentials/manifest"
    from scripts.sidecar_pkg.source_protocol import signed_headers

    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            **signed_headers(config, url, api_key, ts, "manifest", body),
        },
    )
    from scripts.sidecar_pkg.tls import build_context_from_config  # late import keeps
    # stdlib-heavy sidecar slim when TLS is unused.

    try:
        with server_http.urlopen(
            req, timeout=5, context=build_context_from_config(url, config)
        ) as resp:
            from scripts.sidecar_pkg.credentials import response_url_was_redirected

            response_url = resp.geturl()
            if isinstance(response_url, str) and response_url_was_redirected(url, response_url):
                logging.warning("manifest was redirected; check reverse proxy sidecar access")
                return
            if resp.getcode() != 200:
                logging.warning(f"manifest: server returned HTTP {resp.getcode()}")
                return
            try:
                payload = json.loads(resp.read().decode("utf-8"))
            except (json.JSONDecodeError, UnicodeDecodeError) as exc:
                logging.warning(f"manifest: response not JSON ({type(exc).__name__})")
                return
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError) as exc:
        logging.warning(f"manifest: request failed ({type(exc).__name__})")
        return

    if on_resolved is None:
        return
    resolved = payload.get("resolved") if isinstance(payload, dict) else None
    if not isinstance(resolved, dict) or not resolved:
        return
    resolved_count = sum(len(v) for v in resolved.values() if isinstance(v, dict))
    if resolved_count:
        logging.info(
            f"  manifest: server resolved {resolved_count} origin(s) on this cycle "
            f"(consuming into local hint cache)"
        )
    try:
        on_resolved(resolved)
    except Exception as exc:  # pragma: no cover — defensive only
        logging.debug(f"manifest: on_resolved callback raised ({exc})")


@dataclass
class CollectionResult:
    """Structured result from one collection cycle."""

    metrics: list[dict[str, Any]]
    events: list[dict[str, Any]]
    error_count: int
    completed_providers: list[str]
    cowork_batch: Any = None
    #: Remote Cowork session ids this Mac ran (``scripts/sidecar_pkg/cowork_remote.py``);
    #: sent with the first batch so the server can read their usage from the cloud.
    remote_sessions: list[dict[str, str]] = field(default_factory=list)
    #: Session names that changed since the last accepted push (see
    #: ``scripts/sidecar_pkg/session_names.py``); sent with the first batch.
    session_names: list[dict[str, Any]] = field(default_factory=list)
    #: Timestamp watermarks and pending CLI transcript positions for this cycle.
    watermark: Any = None


def run_collection(config: dict[str, Any], providers: list[str] | None = None) -> CollectionResult:
    """Run collection for specified or enabled providers.

    Returns collected metrics, extracted events, errors, and completed provider
    snapshots for the ingest payload.
    """
    # Every store is re-examined once per cycle: a browser that held one
    # open a moment ago may have released it, and a store that was readable
    # may have been locked since.
    from scripts.sidecar_pkg.source_consent import POLICY

    POLICY.configure(config)
    _sidecar_attr("reset_cookie_store_tracking")()

    # The first-run import window, shared with the MiniMax Code probe so the
    # two cannot disagree about how much history a first run covers.
    from scripts.sidecar_pkg.bootstrap import bootstrap_window_days

    # Lazy import — avoids requiring app/ in environments that only use metrics path.
    try:
        from scripts.sidecar_pkg.event_watermark import open_event_watermark

        _watermark = open_event_watermark(config.get("api_url"))
        _events_enabled = True
    except Exception as _e:
        logging.warning(f"Event extraction unavailable: {_e}")
        _watermark = None
        _events_enabled = False

    # Fetch the server-known per-account identity list (issue #272) and
    # the operator-resolved tag-hint map (PR #288 silent-listener). Both
    # views come from a single ``GET /api/v1/fleet/config`` round-trip
    # (PR #290 round-2 review — earlier code issued a second GET for
    # tag hints, doubling the request load on every heartbeat).
    #
    # The identity map is decoupled from credential_token issuance —
    # rows without credentials and configurations with an empty
    # INGEST_API_KEY still contribute their ``account_id`` here, so the
    # per-account attribution fix isn't gated on those conditions
    # (PR #283 review).
    #
    # On a fetch failure the cache retains its prior snapshot — the
    # next cycle retries; a transient outage shouldn't suppress hints
    # for the whole 10-min TTL (PR #283 round-3 review).
    #
    # The whole block (lazy import + cache init + network fetch) is
    # wrapped in a single guarded ``try`` so a failure at any point —
    # including missing credentials module on a frozen binary — falls
    # back to the legacy single-account path without killing
    # ``run_collection``.
    server_accounts_by_provider: dict[str, list[str]] = {}
    server_account_tag_hints: dict[str, dict[str, str]] = {}
    try:
        from scripts.sidecar_pkg.credentials import fetch_identity_hints

        cache = _sidecar_attr("_get_credential_cache")()
        api_url_for_tokens = os.environ.get("RUNWAY_API_URL") or config.get("api_url")
        if api_url_for_tokens and not cache.is_fresh():
            # ``sidecar_id`` (#319) lets the server scope
            # account_tag_hints to this machine's credential tags.
            fetched = fetch_identity_hints(
                api_url_for_tokens,
                sidecar_id=_sidecar_attr("get_hostname")(),
                # Signed → the server returns account ids + tag hints; it
                # redacts both for unsigned callers on a non-loopback bind.
                api_key=os.environ.get("RUNWAY_API_KEY") or config.get("api_key") or None,
                config=config,
            )
            # ``fetched is None`` distinguishes outage from a valid
            # empty response. The cache skips the update on None, so
            # the prior snapshot survives and ``is_fresh()`` returns
            # False at the next call.
            if fetched is not None:
                accounts, tag_hints = fetched
                # ``tag_hints is None`` when the payload omits the
                # field (older server pre-PR #288) — pass-through to
                # ``replace`` keeps the prior hint map intact instead
                # of clobbering it with an empty dict (PR #290
                # round-2 review).
                cache.replace(accounts=accounts, tag_hints=tag_hints)
        server_accounts_by_provider = cache.provider_accounts()
        server_account_tag_hints = cache.provider_tag_hints()
    except Exception as _e:
        # Defensive: never let identity-fetch failures kill collection.
        logging.debug(f"identity-hint fetch skipped: {_e}")

    # Per-sidecar block-counter for the next /fleet/credentials/manifest
    # call (PR #288). Reset at the start of each ``run_collection`` so
    # the counter reflects "this cycle's block queue" only.
    blocked_origins_this_cycle: list[dict[str, str]] = []
    completed_providers_this_cycle: list[str] = []

    all_metrics: list[dict[str, Any]] = []
    all_events: list[dict[str, Any]] = []
    all_session_names: list[dict[str, Any]] = []
    # Set only when Claude Code logs are read per login directory.
    claude_directories: list[tuple[str, str, set[str]]] = []
    from scripts.sidecar_pkg import session_names as _session_names

    _session_names.configure(_sidecar_attr("get_sidecar_dir")() / "session-names.json")
    _session_names.begin_cycle()
    _sidecar_attr("_EVENT_WATERMARK_ALIASES").clear()
    _sidecar_attr("_IDENTITY_REPORT").clear()
    _sidecar_attr("_MINIMAX_CODE_STORES_READ").clear()
    # A parked MiniMax Code cursor advance belongs to the cycle that made
    # it. A cycle that dies between the extraction and the push must not
    # leave it behind for a later cycle to commit — the rows it covers
    # were never stored, and the cursor would step over them.
    _sidecar_attr("_reset_minimax_cursor_state")()
    error_count = 0

    credential_scan_only = providers == []
    if providers is None:
        # No instructions yet (cold start) — collect everything enabled in config
        enabled_providers = config.get("providers", ["all"])
    elif not providers:
        # Empty list is a heartbeat. It still gets the independent credential
        # discovery pass below, while quota and event collection remain idle.
        enabled_providers = []
    else:
        enabled_providers = providers

    registry_providers = _sidecar_attr("__REGISTRY__").get("providers", {})
    bootstrap_days = bootstrap_window_days()

    now = time.monotonic()
    if credential_scan_only:
        last_scanned_at = _sidecar_attr("_CREDENTIAL_DISCOVERY_STATE")["last_scanned_at"]
        # This pass intentionally scans all registry providers, even when
        # quota polling is disabled for them: Fleet must surface detected
        # credentials before an account has usage events or a config row.
        for discover_pid, discover_config in registry_providers.items():
            last_scan = last_scanned_at.get(discover_pid)
            if last_scan is not None and now - last_scan < 600:
                continue
            try:
                _discovered, blocked = _sidecar_attr("GenericCollector").collect_provider(
                    discover_pid,
                    discover_config,
                    account_label_hints=server_account_tag_hints,
                )
                # Ship credential cards so the server can expose known
                # identities even when this provider has no events and is not
                # part of the current quota poll. Never ship local quota cards
                # from this discovery-only pass.
                all_metrics.extend(
                    card
                    for card in _discovered
                    if card.get("remaining") == "Token"
                    and card.get("unit") in ("oauth", "api_key", "cookie")
                )
                blocked_origins_this_cycle.extend(blocked)
                # This provider's local credential scan completed. Reporting
                # it lets the server prune origins that are no longer present;
                # providers skipped by the throttle are deliberately omitted.
                completed_providers_this_cycle.append(discover_pid)
                last_scanned_at[discover_pid] = now
            except Exception as exc:
                logging.debug("credential discovery failed for %s: %s", discover_pid, exc)

    for provider_id, provider_config in registry_providers.items():
        if credential_scan_only or (
            "all" not in enabled_providers and provider_id not in enabled_providers
        ):
            continue
        provider_cycle_complete = False
        provider_manifest_complete = True
        try:
            logging.info(f"  [{provider_id}] collecting...")
            metrics, blocked = _sidecar_attr("GenericCollector").collect_provider(
                provider_id, provider_config, account_label_hints=server_account_tag_hints
            )
            provider_cycle_complete = True
            blocked_origins_this_cycle.extend(blocked)
            # Mirror the server's token-only predicate (see fleet_ingest.py) so the
            # log lines line up with what the ingest endpoint actually does.
            token_cards = sum(
                1
                for c in metrics
                if c.get("remaining") == "Token" and c.get("unit") in ("oauth", "api_key", "cookie")
            )
            quota_cards = len(metrics) - token_cards
            if quota_cards and token_cards:
                logging.info(
                    f"  [{provider_id}] {quota_cards} quota card(s), {token_cards} token card(s)"
                )
            elif quota_cards:
                logging.info(f"  [{provider_id}] {quota_cards} quota card(s)")
            elif token_cards:
                logging.info(
                    f"  [{provider_id}] pushed {token_cards} token card(s) (server fetches quota)"
                )
            else:
                logging.info(f"  [{provider_id}] no data")
            all_metrics.extend(metrics)

            # Events block. Per-account iteration (issue #272). Resolve the host's
            # local identity first, then intersect with the server's per-
            # account list. We never iterate a server-side account that
            # doesn't match our local discovery — those belong to other
            # sidecar hosts, and stamping events under them would leak
            # another user's account_id into our event stream.
            directory_scoped = provider_id in {"anthropic", "chatgpt"} and bool(
                _sidecar_attr("custom_login_dirs")(
                    "CLAUDE_CONFIG_DIR" if provider_id == "anthropic" else "CODEX_HOME"
                )
            )
            if _events_enabled and _watermark is not None and directory_scoped:
                directories: list[tuple[str, str, set[str]]] = []
                failures, provider_manifest_complete = _sidecar_attr("_extract_directory_events")(
                    provider_id,
                    _watermark,
                    bootstrap_days,
                    server_account_tag_hints,
                    all_events,
                    blocked_origins_this_cycle,
                    directories,
                )
                error_count += failures
                if failures:
                    provider_cycle_complete = False
                if directories:
                    _sidecar_attr("_IDENTITY_REPORT")[provider_id] = _directory_identity(
                        directories
                    )
                    if provider_id == "anthropic":
                        claude_directories = directories
                _sidecar_attr("_collect_session_names_for_provider")(provider_id, all_session_names)
            elif (
                _events_enabled
                and _watermark is not None
                and provider_id in _sidecar_attr("_EVENT_PROVIDERS")
            ):
                from scripts.sidecar_pkg.identity import canonical_account_id

                # Canonical form (lowercased email) so the membership check
                # against the server's account list and the stamped events
                # match the ids the server stores.
                local_account_id = canonical_account_id(
                    _sidecar_attr("_LEGACY_EVENT_ACCOUNT_DISCOVERY")[provider_id]()
                )
                # The provider whose *identity* these events carry, which is
                # not always the provider being iterated: the MiniMax Code
                # ledger runs under its own scheduling id but its events
                # carry ``provider_id="minimax"`` and belong to the operator's
                # MiniMax account (#928). The server's account list is the
                # identity provider's, for the same reason the hint and the
                # taggable origin are.
                identity_provider_id = _sidecar_attr("_EVENT_IDENTITY_PROVIDER").get(
                    provider_id, provider_id
                )
                provider_accounts = server_accounts_by_provider.get(identity_provider_id) or []

                # Silent-listener for events (PR #290 follow-up — the
                # token-card path has had this since #288, but events
                # shipped under "default" with no surface in the
                # Untagged Credentials dialog). Apply the same hint /
                # block pattern as the token-card branch above, so a
                # provider like MiniMax whose quota gauge lives at the
                # operator's chosen account_id (not "default") merges
                # with the sidecar's event stream the moment the
                # operator tags the origin via the dashboard.
                #
                # PR #318 round-2 review (Hermes): the branch-level
                # ``event_hint`` here only consults the iterating
                # provider's own hint bucket — NOT every canonical
                # provider that ``_OC_CANONICAL_MAP`` can retag events
                # to. The earlier dual-key walk spread the MiniMax
                # identity to unrelated opencode sub-providers
                # (``opencode-openai``, ``opencode-anthropic``, ...) by
                # stamping ``scoped_accounts = [event_hint]`` for the
                # whole iteration. The per-event ``canonical_hints``
                # forwarding in ``parse_opencode_events`` already
                # closes the card-split on its own (it applies the
                # canonical provider's hint to events that actually
                # retag to that provider), so this branch just needs
                # to keep iterating under the local identity — events
                # that don't retag continue to ship under "default".
                # The account hint and the taggable origin belong to the
                # *provider* the events are stamped with, which is not always
                # the provider being iterated: the MiniMax Code ledger runs
                # under its own scheduling id but its events carry
                # ``provider_id="minimax"`` and are tagged with the operator's
                # MiniMax account (#928). Reading the hint from the iterating
                # id's own bucket would miss the ``provider:minimax``
                # auto-hint and drop every event back to "default" — the
                # very "Unassigned usage" state this id exists to fix.
                event_origin = _sidecar_attr("credential_origin_for_provider")(identity_provider_id)
                event_hint = server_account_tag_hints.get(identity_provider_id, {}).get(
                    event_origin
                )
                # A unified Grok login names no account: its events follow the
                # login's own origin, which the server's verification tags.
                login_origin = unresolved_unified_origin() if provider_id == "xai" else None
                if login_origin:
                    # Only the login's own hint names it: not a provider-wide
                    # one, nor the server's account list.
                    login_hint = server_account_tag_hints.get(provider_id, {}).get(login_origin)
                    event_origin, event_hint = login_origin, login_hint
                    provider_accounts = []
                    if login_hint:
                        # A login switch: what the previous login made stays with it.
                        _watermark.note_login(provider_id, provider_id, login_hint)

                # PR #318 round-2 re-review (Hermes): the evidence gate below
                # used a proxy (``scoped_accounts == [local or "default"]``
                # + ``event_hint is None``) that was ALSO true for the two
                # *resolved* branches whenever ``local_account_id`` was
                # truthy — a host whose identity the server already knew
                # (branch 1) or whose local identity we chose over
                # cross-host attribution (branch 2) still posted a phantom
                # Untagged entry + "shipping under 'default'" warning even
                # though events shipped under the resolved account.
                # Track untaggedness explicitly instead: only the final
                # else-arm (no server match, no local identity, no hint)
                # is genuinely unresolved, and its events always ship under
                # the legacy ``[local or "default"]`` sentinel — which the
                # warning log below accurately describes.
                untagged = False
                pass_through = provider_id in _sidecar_attr("_PASS_THROUGH_EVENT_PROVIDERS")

                if pass_through:
                    # Not an account-bearing provider: the value only keys the
                    # watermark. Events that name a canonical provider carry their
                    # own account_id/account_source from the extractor.
                    scoped_accounts = [local_account_id or "default"]
                    identity_source = (
                        "local" if local_account_id and local_account_id != "default" else "default"
                    )
                elif (
                    provider_accounts and local_account_id and local_account_id in provider_accounts
                ):
                    # Best case: server knows about us, and our local
                    # identity matches one of its rows.
                    scoped_accounts = [local_account_id]
                    identity_source = "local"
                elif local_account_id and local_account_id != "default":
                    # Server has rows, none of which are us (e.g. local
                    # is some-other-id but the server registered
                    # ``alice@example.com`` only). Falling back to
                    # ``provider_accounts[0]`` would attribute our
                    # events to someone else's account (PR #283 review).
                    # Stamp with our local identity instead — better
                    # than the original #272 leak even if it ends up
                    # under "default".
                    if provider_accounts:
                        logging.debug(
                            "  [%s] local identity %r not in server accounts %r; "
                            "falling back to local identity rather than cross-host attribution",
                            provider_id,
                            local_account_id,
                            provider_accounts,
                        )
                    scoped_accounts = [local_account_id]
                    identity_source = "local"
                elif event_hint:
                    # Local discovery returned the legacy "default"
                    # sentinel (no real identity on this host), but the
                    # operator has tagged this provider's events via
                    # the Untagged Credentials dialog.
                    # Stamp with the operator's choice so the events
                    # land on the quota gauge instead of a standalone
                    # "default" card.
                    scoped_accounts = [event_hint]
                    identity_source = "tag"
                    logging.info(
                        f"  [{provider_id}] events stamped via server hint "
                        f"(origin={event_origin}) → account_id={event_hint}"
                    )
                else:
                    # Neither local discovery nor the server hint
                    # resolved a real account_id — ship under the
                    # legacy "default" sentinel so events don't
                    # disappear. Mark untagged so the evidence gate
                    # below can surface the origin: we only add the
                    # manifest entry when THIS provider actually
                    # extracted events this cycle (PR #318 round-2
                    # review, Hermes warning #3): reporting origins
                    # that no local credential backs produces a
                    # permanent Untagged entry that the operator can
                    # never resolve (no local artifact to map from),
                    # and the prune side never clears it.
                    untagged = True
                    scoped_accounts = [local_account_id or "default"]
                    identity_source = "default"
                    logging.debug(
                        f"  [{provider_id}] events fall through to default "
                        f"(origin={event_origin}); reporting to manifest only "
                        f"if extraction produces events this cycle"
                    )

                # PR #318 round-2 review: gate the manifest entry on
                # evidence. Snapshot ``all_events`` length around the
                # call so we know whether THIS provider contributed any
                # events. Without this gate, the events branch reports
                # every iterating provider's origin unconditionally —
                # a host with no Claude/Codex artifacts publishes a
                # permanent ``provider:anthropic`` / ``provider:chatgpt``
                # Untagged entry for credentials it never had.
                _sidecar_attr("_IDENTITY_REPORT")[provider_id] = {
                    "account_id": scoped_accounts[0],
                    "source": identity_source,
                }
                pre_count = len(all_events)
                extraction_failures = _sidecar_attr("_extract_events_for_provider")(
                    provider_id=provider_id,
                    account_ids=scoped_accounts,
                    watermark=_watermark,
                    bootstrap_days=bootstrap_days,
                    out_events=all_events,
                    server_account_tag_hints=server_account_tag_hints,
                    server_accounts_by_provider=server_accounts_by_provider,
                    account_source=identity_source,
                )
                if login_origin and event_origin == login_origin:
                    for payload in all_events[pre_count:]:
                        if payload.get("provider_id") == provider_id:
                            payload["credential_origin"] = login_origin
                error_count += extraction_failures or 0
                if extraction_failures:
                    provider_cycle_complete = False
                _sidecar_attr("_collect_session_names_for_provider")(provider_id, all_session_names)
                post_count = len(all_events)
                # Evidence gate (PR #318 round-2 W3): only surface an
                # Untagged origin when THIS provider contributed events.
                # PR #318 round-2 re-review W: gate on the explicit ``untagged``
                # flag rather than re-deriving it from ``scoped_accounts``
                # — the old proxy matched the resolved branches 1/2 too.
                if pass_through:
                    # Report the provider each unresolved event used (the one an
                    # operator can tag), once per provider. Events the extractor
                    # already placed on a tagged account are not unresolved.
                    unresolved: list[str] = []
                    skipped: list[str] = []
                    for payload in all_events[pre_count:]:
                        if payload.get("account_source") != "default":
                            continue
                        event_provider = payload.get("provider_id")
                        if not isinstance(event_provider, str) or not event_provider:
                            continue
                        if _sidecar_attr("_is_pass_through_provider")(event_provider):
                            # Nothing an operator can tag (an upstream with no
                            # Runway provider): the events ship under 'default'.
                            # Say so once, or they are unattributable in silence.
                            if event_provider not in skipped:
                                skipped.append(event_provider)
                            continue
                        if event_provider not in unresolved:
                            unresolved.append(event_provider)
                    for event_provider in skipped:
                        logging.info(
                            f"  [{provider_id}] events for {event_provider} have no Runway "
                            "provider to tag — shipping under 'default'."
                        )
                    for event_provider in unresolved:
                        blocked_origins_this_cycle.append(
                            {
                                "provider_id": event_provider,
                                "credential_origin": _sidecar_attr(
                                    "credential_origin_for_provider"
                                )(event_provider),
                                "reason": "events_untagged",
                            }
                        )
                        logging.warning(
                            f"  [{provider_id}] events for {event_provider} untagged "
                            f"(origin={_sidecar_attr('credential_origin_for_provider')(event_provider)}) — "
                            "shipping under 'default' until the operator tags that provider."
                        )
                elif untagged and post_count > pre_count:
                    blocked_origins_this_cycle.append(
                        {
                            # The provider whose account is missing — not the
                            # scheduling id the events were collected under.
                            # The operator tags a *provider*, and the tag is
                            # read from that provider's bucket, so an entry
                            # under the scheduling id could never be cleared.
                            "provider_id": identity_provider_id,
                            "credential_origin": event_origin,
                            # Events still flow (under 'default'); only the account is
                            # missing. Not "token withheld": no quota collection is lost.
                            "reason": "events_untagged",
                        }
                    )
                    logging.warning(
                        f"  [{provider_id}] events untagged (origin={event_origin}) — "
                        "neither local discovery nor the server hint resolved a real account_id; "
                        f"shipping {post_count - pre_count} event(s) under 'default' so they don't disappear. "
                        "Operator will see this in the fleet view's Untagged "
                        "Credentials panel and can tag it to land events on the "
                        "labeled quota card."
                    )
                elif untagged:
                    # No new event is not evidence that this unresolved
                    # origin disappeared; the watermark may simply have
                    # no new messages. Keep the provider out of the
                    # completed manifest so an earlier pending origin is
                    # preserved instead of pruned.
                    provider_manifest_complete = False

        except Exception as e:
            logging.error(f"  [{provider_id}] error: {e}")
            error_count += 1
            provider_cycle_complete = False

        if provider_cycle_complete and provider_manifest_complete:
            completed_providers_this_cycle.append(provider_id)

    # Claude Code's side calls (titles, summaries, ...) captured from its
    # OpenTelemetry events (#1365). They go out under the account this cycle
    # resolved for the Claude logs (per session when several login directories
    # hold several accounts); with no such account yet they stay queued.
    claude_identity = _sidecar_attr("_IDENTITY_REPORT").get("anthropic")
    if _events_enabled and claude_identity:
        try:
            from scripts.sidecar_pkg.otel_receiver import get_receiver

            account_id, account_source = (
                claude_identity["account_id"],
                claude_identity.get("source"),
            )
            by_session: dict[str, tuple[str, str]] = {}
            if claude_directories:
                account_id, account_source, by_session = _route_side_calls(claude_directories)
            all_events.extend(get_receiver().drain(account_id, account_source, by_session))
        except Exception:
            logging.debug("Telemetry events unavailable", exc_info=True)

    cowork_batch = None
    if (
        _events_enabled
        and platform.system() == "Darwin"
        and not credential_scan_only
        and ("all" in enabled_providers or "anthropic" in enabled_providers)
    ):
        try:
            from scripts.sidecar_pkg.cowork_events import collect_cowork

            cowork_batch = collect_cowork(
                Path.home() / "Library/Application Support/Claude/local-agent-mode-sessions",
                _sidecar_attr("get_sidecar_dir")() / "cowork-progress.json",
                server_account_tag_hints.get("anthropic", {}),
                existing_events=all_events,
            )
            all_events.extend(cowork_batch.events)
            blocked_origins_this_cycle.extend(cowork_batch.blocked)
            # An unresolved idle source must not disappear from the pending view.
            if cowork_batch.blocked and "anthropic" in completed_providers_this_cycle:
                completed_providers_this_cycle.remove("anthropic")
        except Exception:
            logging.warning("Cowork token extraction unavailable", exc_info=True)
            error_count += 1
            if "anthropic" in completed_providers_this_cycle:
                completed_providers_this_cycle.remove("anthropic")

    remote_sessions: list[dict[str, str]] = []
    if (
        _events_enabled
        and platform.system() == "Darwin"
        and not credential_scan_only
        and ("all" in enabled_providers or "anthropic" in enabled_providers)
    ):
        try:
            from scripts.sidecar_pkg.cowork_remote import collect_remote_session_hints

            remote_sessions = collect_remote_session_hints(
                Path.home() / "Library/Application Support/Claude/local-agent-mode-sessions"
            )
        except Exception:
            logging.debug("Remote Cowork session ids unavailable", exc_info=True)

    # Silent-listener manifest (PR #288): report every credential the
    # sidecar couldn't resolve this cycle, even if zero — silent cycles
    # let the server prune stale pending entries. The POST is gated on
    # the same INGEST_API_KEY HMAC scheme as /fleet/ingest.
    #
    # A cookie store that could not be read is reported as an unavailable
    # credential source, so the server does not mistake the provider for one
    # nobody is signed into. The entries carry the store, the reason and the
    # remedy - never a cookie value, an account id or a filesystem path.
    blocked_source_entries_this_cycle = _sidecar_attr("blocked_source_entries")()
    blocked_origins_this_cycle.extend(blocked_source_entries_this_cycle)

    # Send provider completion explicitly. The server prunes only origins
    # for providers listed here, so a raised scrape/extractor cannot turn
    # an omitted provider into an empty snapshot.
    if blocked_origins_this_cycle:
        logging.info(
            f"  manifest: posting {len(blocked_origins_this_cycle)} blocked "
            f"credential origin(s) to /fleet/credentials/manifest"
        )

    def _consume_resolved_into_cache(
        resolved: dict[str, dict[str, str]],
    ) -> None:
        """Replace the cached hints of the providers the server answered for.

        The server's answer for a provider is complete, so the bucket is
        replaced rather than merged into: a hint the sidecar cached before
        the account was archived (or before the tag was deleted) is dropped
        on this cycle, instead of surviving until the next ``/fleet/config``
        round-trip. Providers the server did not answer for keep what the
        sidecar holds.
        """
        nonlocal server_account_tag_hints
        # The next ``run_collection`` cycle's cache refresh will overwrite this
        # with whatever the server says at that point; until then the live map
        # carries the server's answer so the current run's downstream callers
        # see it without waiting for the next ``/fleet/config``.
        server_account_tag_hints = _sidecar_attr("_apply_resolved_hints")(
            server_account_tag_hints, resolved
        )
        # Also update the persistent cache so the next cycle doesn't
        # re-fetch what we just learned.
        try:
            cache = _sidecar_attr("_get_credential_cache")()
            cache.replace(tag_hints=server_account_tag_hints)
        except Exception as _cache_exc:  # pragma: no cover — defensive only
            logging.debug(f"manifest: cache.replace skipped ({_cache_exc})")

    if error_count > 0:
        logging.debug(
            f"manifest: posting on a partial cycle (error_count={error_count}); "
            "blocked origins from healthy providers still ship, "
            "providers that raised are absent from completed_providers so "
            "their pending rows are NOT pruned"
        )
    # Post on partial cycles so healthy providers' blocked origins are
    # updated. ``completed_providers_this_cycle`` lets the server prune
    # those providers while retaining rows for any failed provider.
    try:
        _sidecar_attr("_post_credential_manifest")(
            api_url=(os.environ.get("RUNWAY_API_URL") or config.get("api_url")),
            api_key=(os.environ.get("RUNWAY_API_KEY") or config.get("api_key") or ""),
            sidecar_id=_sidecar_attr("get_hostname")(),
            entries=blocked_origins_this_cycle,
            completed_providers=completed_providers_this_cycle,
            observations=_sidecar_attr("_credential_health_observations")(all_metrics),
            # The providers whose hints this sidecar holds: the server answers
            # for those too, so a hint it no longer holds is dropped on this
            # cycle instead of surviving until the next /fleet/config. A
            # provider whose hints were all retracted is no longer in the map,
            # so it is not asked about again.
            hint_providers=sorted(server_account_tag_hints),
            on_resolved=_consume_resolved_into_cache,
            config=config,
        )
    except Exception as _e:
        logging.debug(f"manifest: skipped ({_e})")

    # One classified line per cookie store that could not be used, instead
    # of a traceback per cookie name per store per cycle.
    _sidecar_attr("report_cookie_stores")()

    # Name the git repository each event's working directory belongs to, so
    # two checkouts of one repository group under one project even when their
    # folders are named differently. The server cannot do this — it never reads
    # the client's filesystem — and only the name travels, never the remote
    # URL. Best-effort: an event whose directory is not a repository keeps the
    # folder-name label.
    try:
        from scripts.sidecar_pkg import git_identity

        # A directory resolved once keeps its name across restarts, after the
        # worktree is deleted.
        git_identity.configure(_sidecar_attr("get_sidecar_dir")() / "git-identity.json")
        git_identity.annotate_project_refs(all_events)
    except Exception as _e:
        logging.debug(f"git identity: skipped ({_e})")

    return CollectionResult(
        all_metrics,
        all_events,
        error_count,
        completed_providers_this_cycle,
        cowork_batch,
        remote_sessions,
        _session_names.select_for_push(all_session_names),
        _watermark,
    )


def _commit_session_names(records: list[dict[str, Any]]) -> None:
    try:
        from scripts.sidecar_pkg import session_names

        session_names.commit(records)
    except Exception as exc:
        logging.debug("session names: commit failed (%s)", type(exc).__name__)


def _discard_session_names() -> None:
    try:
        from scripts.sidecar_pkg import session_names

        session_names.discard()
    except Exception as exc:
        logging.debug("session names: discard failed (%s)", type(exc).__name__)
