"""Provider-config update flow.

Moved verbatim out of system_provider_config.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence
from typing import Any

from fastapi import HTTPException
from sqlmodel import Session, select

from app.api.endpoints.system_provider_config_models import (
    CredentialSourcePreference as _CredentialSourcePreference,
)
from app.api.endpoints.system_provider_config_models import (
    ProviderConfigUpdate as _ProviderConfigUpdate,
)
from app.core.utils import scrub_log
from app.models.db import (
    CredentialSource,
    ProviderConfig,
)
from app.services import auth_failures, source_controls
from app.services.billing_type import BillingType
from app.services.collector_manager import manager
from app.services.identity_lock import manual_config_lock
from app.services.source_controls_rev import reserve_source_writes
from app.services.token_cache import token_cache

logger = logging.getLogger("app.api.endpoints.system_provider_config")


def _row_exists(session: Session, provider_id: str, account_id: str) -> bool:
    """Cheap EXISTS check used by the preview endpoint. Single-row
    SELECT with LIMIT 1 — faster than loading the full ProviderConfig
    row when we only need to know whether one is there."""
    from sqlmodel import func

    stmt = (
        select(func.count())
        .select_from(ProviderConfig)
        .where(
            ProviderConfig.provider_id == provider_id,
            ProviderConfig.account_id == account_id,
        )
        .limit(1)
    )
    return session.exec(stmt).one() > 0


def _update_credential_source_preferences(
    session: Session,
    provider_id: str,
    account_id: str,
    preferences: list[_CredentialSourcePreference],
    *,
    all_machines: bool = False,
) -> dict[str, tuple[bool, int]]:
    by_id = {item.source_id: item for item in preferences}
    if len(by_id) != len(preferences):
        raise HTTPException(status_code=422, detail="Duplicate credential source id")
    known = {
        source.source_id: source
        for source in session.exec(
            select(CredentialSource).where(
                CredentialSource.provider_id == provider_id,
                CredentialSource.account_id == account_id,
            )
        ).all()
    }
    if set(by_id) - set(known):
        raise HTTPException(status_code=404, detail="Unknown credential source")
    if set(known) - set(by_id):
        raise HTTPException(
            status_code=422,
            detail="Credential source preferences must include every known source",
        )
    sibling_groups: dict[str, list[CredentialSource]] = {}
    if all_machines:
        for source in known.values():
            if source.credential_origin and source.sidecar_id:
                sibling_groups.setdefault(source.credential_origin, []).append(source)

    applied_origins: set[str] = set()
    for item in preferences:
        source = known[item.source_id]
        siblings: Sequence[CredentialSource] = [source]
        if all_machines and source.credential_origin and source.sidecar_id:
            if source.credential_origin in applied_origins:
                continue
            applied_origins.add(source.credential_origin)
            siblings = sibling_groups[source.credential_origin]
        for sibling in siblings:
            sibling_preference = by_id.get(sibling.source_id)
            if sibling_preference is None:
                continue
            sibling.enabled = sibling_preference.enabled
            sibling.priority = sibling_preference.priority
            session.add(sibling)
    return {source_id: (item.enabled, item.priority) for source_id, item in by_id.items()}


def _touch_manual_config_source(
    session: Session, provider_id: str, account_id: str
) -> dict[str, Any]:
    """The durable half of keeping dashboard credentials as a source bundle (runs in a thread)."""
    from app.services.credential_sources import touch_source

    source = touch_source(
        session,
        provider_id=provider_id,
        account_id=account_id,
        source_id=f"config:{provider_id}:{account_id}",
        source_type="config",
        source_label="Manual configuration",
    )
    return {"enabled": source.enabled, "priority": source.priority}


async def _store_manual_config_cache(
    provider_id: str, account_id: str, tokens: dict[str, str], preference: dict[str, Any]
) -> None:
    """The in-memory half: runs after the durable half has committed."""
    await token_cache.store(
        provider_id,
        tokens,
        account_id=account_id,
        source="config",
        source_id=f"config:{provider_id}:{account_id}",
        source_metadata={
            "source_type": "config",
            "source_label": "Manual configuration",
            "enabled": preference["enabled"],
            "priority": preference["priority"],
        },
    )


async def _drop_pasted_key_from_cache(provider_id: str, account_id: str) -> None:
    """Forget a dashboard-pasted key without disturbing sidecar-discovered credentials.

    ``token_cache.remove`` would drop the whole account — every sidecar source bundle
    included, which then sit missing until each machine's next push. Only the pasted
    key's own ``config:`` source and the merged key fields go.
    """
    await token_cache.remove_tokens(provider_id, account_id, {"api_key", "oauth_token"})
    await token_cache.remove_source(provider_id, account_id, f"config:{provider_id}:{account_id}")


async def _apply_provider_config_update(  # noqa: PLR0915 — known-debt: per-field validation + persistence, refactor tracked separately
    session: Session,
    provider_id: str,
    account_id: str,
    body: _ProviderConfigUpdate,
    *,
    detected_billing_type: BillingType | None = None,
) -> None:
    """Upsert the ``(provider_id, account_id)`` row and propagate credentials
    to the in-memory token cache under the same ``account_id``.

    Shared core of the provider-config PUT. Callers are responsible for any
    row-count / account_id guards before invoking this helper.

    ``detected_billing_type`` is a model something *proved* (the account's own
    published cards), not one a person picked. It is recorded as a detection, so
    the repair that prices the accounts predating detection never mistakes it
    for a choice.
    """
    # Lazy: this module is imported by system_provider_config_claude for _row_exists.
    from app.api.endpoints.system_provider_config_claude import (
        normalize_claude_session_cookie as _normalize_claude_session_cookie,
    )
    from app.api.endpoints.system_provider_config_claude import (
        normalize_pasted_api_key as _normalize_pasted_api_key,
    )

    # Only a credential write/clear earns a fresh auth verdict; a label / enabled /
    # archive-only save must not dismiss a live "provider rejected it" flag (during
    # error backoff that flag is the only signal).
    credential_changed = (
        body.api_key is not None
        or body.session_cookie is not None
        or bool(body.clear_api_key)
        or bool(body.clear_session_cookie)
    )

    # The token cache takes a lock that another task can hold while it waits for SQLite's
    # writer, so no cache call may run while this request has a write transaction open. The
    # cache calls are collected here and run after the one commit; the durable steps that
    # need the row's transaction run inside it.
    cache_actions: list[Callable[[], Awaitable[None]]] = []
    sql_steps: list[Callable[[], None]] = []

    def _defer_manual_config_source(tokens: dict[str, str]) -> None:
        preference: dict[str, Any] = {}
        sql_steps.append(
            lambda: preference.update(_touch_manual_config_source(session, provider_id, account_id))
        )
        cache_actions.append(
            lambda: _store_manual_config_cache(provider_id, account_id, tokens, preference)
        )

    def _load_row() -> tuple[ProviderConfig, bool]:
        # Take SQLite's writer first: a read snapshot cannot be upgraded to a write later.
        reserve_source_writes(session)
        found = session.exec(
            select(ProviderConfig).where(
                ProviderConfig.provider_id == provider_id,
                ProviderConfig.account_id == account_id,
            )
        ).first()
        if found is None:
            # A new account is only added in the commit step: a request that fails must not
            # leave an enabled account behind.
            found = ProviderConfig(
                provider_id=provider_id,
                account_id=account_id,
                enabled=body.enabled if body.enabled is not None else True,
            )
            is_new = True
        else:
            is_new = False
        # Short transaction: the writer is not held while the request mutates the row.
        session.commit()
        if not is_new:
            session.refresh(found)
        return found, is_new

    row, row_is_new = await asyncio.to_thread(_load_row)

    if body.enabled is not None:
        row.enabled = body.enabled
    if body.archived is not None:
        row.archived = body.archived
        # Archiving a provider should stop collection — the user explicitly
        # chose to hide it, so no point wasting poll cycles.
        if body.archived and row.enabled:
            row.enabled = False
        # Unarchiving restores collection so the provider is usable again,
        # but only when the caller did not explicitly state enabled (the
        # UI's Restore action sends ``{"archived": false}`` alone).
        elif body.enabled is None and not body.archived and not row.enabled:
            row.enabled = True
    # PR #317 round-2 re-review warning: enforce the archive invariant AFTER
    # both field assignments. A plain ``{"enabled": true}`` PUT on an
    # archived row (exactly what the dialog's master switch sends for every
    # disabled account) used to leave the row ``archived=True,
    # enabled=True`` — re-caching its credential and respawning a collector
    # while ``archived_pairs`` kept hiding it from the fleet view (invisible
    # collection). An archived row must never be enabled implicitly; the
    # only way out is an explicit ``archived: false`` un-archive, which the
    # assignment above handles before this invariant runs.
    if row.archived and row.enabled:
        row.enabled = False
    if body.account_label is not None:
        row.account_label = body.account_label or None
    if body.poll_interval_seconds is not None:
        row.poll_interval_seconds = (
            body.poll_interval_seconds if body.poll_interval_seconds > 0 else None
        )
    if body.collection_strategies is not None:
        # None list = leave as is; empty list = every strategy disabled. A list naming
        # nothing this provider supports says nothing: back to the defaults (NULL).
        supported = {entry.get("id") for entry in manager.get_supported_strategies(provider_id)}
        normalized = [entry for entry in body.collection_strategies if entry.get("id") in supported]
        disable_all = bool(supported) and not body.collection_strategies
        row.strategies = normalized if normalized or disable_all else None
    if body.opencode_workspace_id is not None and provider_id == "opencode":
        row.opencode_workspace_id = body.opencode_workspace_id.strip() or None
    if body.billing_type is not None:
        row.billing_type = body.billing_type
        # A person wrote this value, including a deliberate "unknown": it is
        # theirs, and a later proof never overwrites it.
        row.billing_type_source = "operator"
    elif detected_billing_type is not None:
        # Something proved this, nobody chose it: the account's own cards
        # decided. The source column says so, so the repair that prices the
        # accounts predating detection never mistakes it for a choice.
        row.billing_type = detected_billing_type
        row.billing_type_source = "detected"
    if body.clear_api_key is True:
        # Explicit-clear flag wins over any same-field write in the body
        # (the UI sends one or the other, not both). Wipe the stored encrypted
        # blob and invalidate the token-cache entry so stale creds don't linger
        # in collectors that hot-path from cache (PR #287).
        row.api_key = None
        cache_actions.append(lambda: _drop_pasted_key_from_cache(provider_id, account_id))
    if body.api_key is not None and body.clear_api_key is not True:
        # Empty string = clear the stored key; non-empty = encrypt and store
        val = _normalize_pasted_api_key(body.api_key)
        row.api_key = val if val else None

        if not val:
            # Documented empty-string clear (the API/script path — the UI
            # sends clear_api_key) must invalidate the cache mirror too, or
            # collectors keep using the removed key until its TTL expires.
            # Same shape as the clear_api_key branch above (PR #287).
            cache_actions.append(lambda: _drop_pasted_key_from_cache(provider_id, account_id))

        # Propagate to token_cache if this is also mapped as an OAuth token.
        # Stamp under the resolved account_id (no longer hard-coded "default")
        # so the new per-account endpoint keeps credentials and identity aligned.
        if row.api_key and provider_id in (
            "chatgpt",
            "anthropic",
            "gemini",
            "ollama",
            "kimi_coding",
            "opencode",
        ):
            tokens = {"oauth_token": row.api_key}

            # For ChatGPT, try to extract the account_id from the token if it's a JWT
            if provider_id == "chatgpt":
                from app.core.utils import IdentityExtractor

                acc_id = IdentityExtractor.get_openai_account_id_from_jwt(row.api_key)
                if acc_id:
                    tokens["account_id"] = acc_id

            # If this looks like a Claude session key or bundle, also map it to cookie slots
            if provider_id == "anthropic" and (
                "sessionKey=" in row.api_key or row.api_key.startswith("sk-ant-sid")
            ):
                tokens["session_cookie"] = row.api_key
                tokens["cookie_sessionKey"] = row.api_key

            # Ollama reads the API key under the "api_key" token-cache slot.
            if provider_id == "ollama":
                tokens["api_key"] = row.api_key

            # Kimi Coding is the same pattern: the collector resolves a
            # dashboard paste from the api_key slot (issue #343) — without
            # this mirror an account-keyed row never reaches the collector.
            if provider_id == "kimi_coding":
                tokens["api_key"] = row.api_key

            if provider_id == "opencode":
                tokens["api_key"] = row.api_key

            _defer_manual_config_source(tokens)
        elif row.api_key and provider_id == "xai":
            # A dashboard paste is an access bearer, not a refresh token.
            _defer_manual_config_source({"xai_access": row.api_key})
    oai_sc_val: str | None = None  # may be extracted from pasted cookie string below
    # The explicit flag and the documented empty-string clear (the API/script
    # path) are one operation: both must invalidate the cache mirror, or
    # collectors keep using the removed cookie.
    if body.clear_session_cookie is True or body.session_cookie == "":
        # Mirror of the clear_api_key path above — wipe both session_cookie
        # and the oai-sc companion (ChatGPT-only) and invalidate cache.
        row.session_cookie = None
        row.oai_sc_cookie = None
        session_token_keys = {
            "session_cookie",
            "cookie_session",
            "cookie_sessionKey",
            "cookie___Secure-next-auth.session-token",
            "console_session",
            "cookie_oai-sc",
        }
        cache_actions.append(
            lambda: token_cache.remove_tokens(provider_id, account_id, session_token_keys)
        )
        cache_actions.append(
            lambda: token_cache.remove_source_tokens(
                provider_id, account_id, f"config:{provider_id}:{account_id}", session_token_keys
            )
        )
    elif body.session_cookie is not None:
        val = body.session_cookie
        if val and (";" in val or "=" in val):
            # Attempt to extract common session tokens from a full cookie string
            found = None
            if provider_id == "anthropic":
                found = _normalize_claude_session_cookie(val)
            elif provider_id == "chatgpt":
                # Handle both monolithic and NextAuth.js chunked (.0 / .1) session tokens.
                # Also extract oai-sc if present — it is required by /api/auth/session.
                chunk0: str | None = None
                chunk1: str | None = None
                for part in val.split(";"):
                    part = part.strip()
                    if part.startswith("__Secure-next-auth.session-token.0="):
                        # len("__Secure-next-auth.session-token.0=") == 35
                        chunk0 = part[35:]
                    elif part.startswith("__Secure-next-auth.session-token.1="):
                        chunk1 = part[35:]
                    elif part.startswith("__Secure-next-auth.session-token="):
                        # len("__Secure-next-auth.session-token=") == 33
                        found = part[33:]
                    elif part.startswith("oai-sc="):
                        oai_sc_val = part[7:]
                if chunk0:
                    found = chunk0 + (chunk1 or "")
            elif provider_id == "opencode":
                # If the pasted string contains __Host-console_session,
                # keep the FULL string in the DB column — the split below
                # pulls both cookies out of it. Otherwise (bare auth value
                # or only the auth cookie) collapse to the bare auth value
                # for backwards compatibility.
                if "__Host-console_session=" in val:
                    found = val
                else:
                    for part in val.split(";"):
                        part = part.strip()
                        if part.startswith("auth="):
                            found = part[5:].strip()
                            break

            if found:
                val = found

        row.session_cookie = val if val else None

        # Persist oai-sc alongside session cookie (ChatGPT only)
        if provider_id == "chatgpt":
            row.oai_sc_cookie = oai_sc_val  # None clears an existing value

        # Propagate to token_cache so collectors can find it immediately.
        # Stamp under the resolved account_id so dashboard-saved credentials
        # and the collector's resolved identity stay aligned in the cache.
        if row.session_cookie and provider_id != "opencode":
            # Map generic session_cookie to all common provider-specific keys
            # to ensure the manual override works across various collector implementations.
            tokens = {
                "session_cookie": row.session_cookie,
                "cookie_session": row.session_cookie,
                "cookie_sessionKey": row.session_cookie,
                "cookie___Secure-next-auth.session-token": row.session_cookie,
            }
            if provider_id == "chatgpt" and oai_sc_val:
                tokens["cookie_oai-sc"] = oai_sc_val

            _defer_manual_config_source(tokens)

    def _commit_row() -> None:
        # Take the writer first: the row's changes flush into this transaction, so a read
        # snapshot is never upgraded. One transaction covers the row, its source and the
        # archive's retire step.
        if row_is_new:
            session.add(row)
        reserve_source_writes(session)
        for step in sql_steps:
            step()
        if body.archived:
            # Retire the secret the server still holds at rest for this account:
            # an enrolled machine's credential lives in a durable contribution, and
            # the cache reloads every durable bundle on the next revision change —
            # so the retired account would get it back without this. Part of the
            # archive transaction: a failed commit leaves the account and its
            # credential alone.
            source_controls.retire_contributions_for_account(session, provider_id, account_id)
        session.commit()

    async with manual_config_lock():
        await asyncio.to_thread(_commit_row)
        for cache_action in cache_actions:
            await cache_action()
        # A replaced/removed credential deserves a fresh verdict: drop any stale
        # "provider rejected it" flag so the next collection re-evaluates.
        if credential_changed:
            auth_failures.clear(provider_id, account_id)
        if body.archived:
            # An archived account holds no live credential: evict its cache entry
            # the way the Remove path does. Otherwise the retired account keeps a
            # bundle that only reads "expired" and stays refreshable. Idempotent —
            # every write that asserts the archived state re-asserts it.
            #
            # This runs after the commit and after the credential mirroring above:
            # a request that archives *and* stores a key would otherwise re-cache
            # the credential it just archived.
            await token_cache.remove(provider_id, account_id)
            auth_failures.clear(provider_id, account_id)
    # Invalidate server-side fleet/limits caches so archived/restored
    # providers appear or disappear immediately on the next dashboard poll.
    from app.core.cache import cache_clear

    cache_clear()
    # Trigger immediate sync and collection to reflect changes in dashboard
    # instantly. `force=True` bypasses the 60s throttle so a disable takes
    # effect now; `collect_one` is skipped when no collector remains for
    # this provider (every account disabled / archived) so we don't refresh
    # cards for a provider the user just turned off.
    try:
        await manager.sync_collectors(force=True)
        if any(key.startswith(f"{provider_id}:") for key in manager.smart_collectors):
            await manager.collect_one(provider_id)
    except Exception as e:
        logger.warning(
            f"Failed to trigger sync after config update for {scrub_log(provider_id)}: {e}"
        )

    # Wake poller so a per-provider interval change applies on the next tick.
    from app.services.poller import poller

    poller.wake()


# Public names for the module-boundary rule. The facade re-exports the private names.
apply_provider_config_update = _apply_provider_config_update
drop_pasted_key_from_cache = _drop_pasted_key_from_cache
row_exists = _row_exists
store_manual_config_cache = _store_manual_config_cache
touch_manual_config_source = _touch_manual_config_source
update_credential_source_preferences = _update_credential_source_preferences
