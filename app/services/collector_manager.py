"""
Manages collection of AI provider quotas with smart differential fetching.

This module orchestrates all collectors and wraps them with SmartCollector
for intelligent caching to reduce API calls while maintaining fresh data.
Now supports multi-account dynamic spawning based on discovered tokens.
"""

import asyncio
import logging
import time
from datetime import datetime
from typing import Any

import httpx

from app.core.utils import IdentityExtractor, has_refresh_credential, scrub_log
from app.services.collector_claude_identity import CollectorClaudeIdentity
from app.services.collector_failover import (
    IDENTITY_VERIFIER_SUFFIX,
    CollectorFailover,
    is_verifier_key,
)
from app.services.collectors.anthropic import AnthropicCollector
from app.services.collectors.anthropic_console import AnthropicConsoleCollector
from app.services.collectors.antigravity import AntigravityCollector
from app.services.collectors.chatgpt import ChatGPTCollector
from app.services.collectors.deepseek import DeepSeekCollector
from app.services.collectors.gemini import GeminiCollector
from app.services.collectors.github import GitHubCollector
from app.services.collectors.kimi_api import KimiApiCollector
from app.services.collectors.kimi_coding import KimiCodingCollector
from app.services.collectors.kimi_k2 import KimiK2Collector
from app.services.collectors.minimax import MiniMaxCollector
from app.services.collectors.ollama import OllamaCollector
from app.services.collectors.opencode import OpenCodeCollector
from app.services.collectors.openrouter import OpenRouterCollector
from app.services.collectors.xai import XaiCollector
from app.services.collectors.zai import ZaiCollector
from app.services.credential_sources import is_sidecar_source
from app.services.identity_lock import manual_config_lock
from app.services.refresh_policy import (
    KEEP_ALIVE_PROVIDERS,
    keep_alive_for,
    machine_owns_credential,
    parse_provider_flags,
)
from app.services.smart_collector import SmartCollector
from app.services.token_cache import token_cache

logger = logging.getLogger(__name__)


# Pending sources verified per provider per cycle (oldest-due first), so a host reporting
# many unidentifiable credentials cannot turn every cycle into a burst of upstream calls.
MAX_VERIFICATIONS_PER_CYCLE = 5
# What ingest calls a push that carries no sidecar id; keys the retry state the same way.
LOCAL_SIDECAR_ID = "local"


def verifier_key(provider_id: str) -> str:
    """Smart-collector key of a provider's identity-verification run."""
    return f"{provider_id}:default{IDENTITY_VERIFIER_SUFFIX}"


class CollectorManager(CollectorFailover, CollectorClaudeIdentity):
    """
    Manages collection of all AI provider quotas with support for multiple accounts.

    Dynamically spawns SmartCollector instances for:
    1. Default/Static accounts (configured via ENV)
    2. Dynamic accounts (ingested from sidecars via token_cache)
    """

    def __init__(self):
        """Initialize collector registry."""
        self._sync_lock = asyncio.Lock()
        # Registry of available collector classes and their default settings
        self.collector_registry = {
            "anthropic": (AnthropicCollector, "Claude (Anthropic)", 900),
            "anthropic_console": (AnthropicConsoleCollector, "Claude · Console balance", 900),
            "antigravity": (AntigravityCollector, "Antigravity", 900),
            "gemini": (GeminiCollector, "Gemini", 900),
            "github": (GitHubCollector, "GitHub Copilot", 900),
            "chatgpt": (ChatGPTCollector, "ChatGPT", 900),
            "opencode": (OpenCodeCollector, "OpenCode", 900),
            "zai": (ZaiCollector, "zAI", 900),
            "kimi_api": (KimiApiCollector, "Kimi API", 900),
            "kimi_coding": (KimiCodingCollector, "Kimi Coding", 900),
            "kimi_k2": (KimiK2Collector, "Kimi K2", 900),
            "openrouter": (OpenRouterCollector, "OpenRouter", 900),
            "deepseek": (DeepSeekCollector, "DeepSeek", 900),
            "minimax": (MiniMaxCollector, "MiniMax", 900),
            "ollama": (OllamaCollector, "Ollama Cloud", 900),
            "xai": (XaiCollector, "xAI (Grok)", 900),
        }

        # Active collectors keyed by "provider_id:account_id"
        self.smart_collectors: dict[str, SmartCollector] = {}
        self._source_memory = {}
        self._client = None
        self.last_sync_time: float = 0.0
        # After a failed config load, retry soon but not on every request.
        self._sync_retry_at: float = 0.0
        self.credential_source_preferences: dict[tuple[str, str], dict[str, tuple[bool, int]]] = {}
        # Outcomes recorded while a sync reads its snapshot: replayed over it.
        self._health_since_load: list[tuple[str, list]] | None = None
        # (provider, account) -> source_id -> (last health, next_retry_at): what failover needs
        # to push a rejected credential behind working ones and rest it between retries.
        self._credential_source_state: dict[
            tuple[str, str], dict[str, tuple[str, datetime | None]]
        ] = {}
        self._collect_lock = asyncio.Lock()
        self._collect_future: asyncio.Future | None = None
        self.last_collection_outcomes: list[dict[str, Any]] = []
        # Concurrency limit: max 10 collectors running at once
        self._semaphore = asyncio.Semaphore(10)

        logger.info(
            f"CollectorManager initialized with {len(self.collector_registry)} registered providers"
        )

    def _sync_throttled(self) -> bool:
        now = time.time()
        return now < self._sync_retry_at or now - self.last_sync_time < 60.0

    @staticmethod
    def _load_provider_config_snapshot() -> tuple[dict[str, dict[str, Any]], bool]:
        """Saved configs as ``provider_id -> account_id -> values``; runs in a thread.

        The nested map handles multi-account overrides. The second value says whether any
        enabled row holds a pasted credential.
        """
        from types import SimpleNamespace

        from sqlmodel import Session
        from sqlmodel import select as sqlselect

        from app.core.db import engine
        from app.models.db import ProviderConfig

        db_configs: dict[str, dict[str, Any]] = {}
        has_manual_credentials = False
        with Session(engine) as session:
            for r in session.exec(sqlselect(ProviderConfig)).all():
                # Keep a detached value snapshot. Retaining ORM instances makes later
                # attribute reads fail when expire_on_commit is enabled (and can trigger
                # implicit DB access).
                db_configs.setdefault(r.provider_id, {})[r.account_id] = SimpleNamespace(
                    enabled=r.enabled,
                    archived=r.archived,
                    poll_interval_seconds=r.poll_interval_seconds,
                    account_label=r.account_label,
                    strategies=r.strategies,
                )
                if r.enabled and (r.api_key or r.session_cookie):
                    has_manual_credentials = True
        return db_configs, has_manual_credentials

    @staticmethod
    def _touch_manual_config_sources() -> list[tuple[Any, tuple[bool, int]]]:
        """Register each pasted credential's source row; runs in a thread.

        Returns the values to publish to the token cache with the operator's preference.
        """
        from types import SimpleNamespace

        from sqlmodel import Session, col
        from sqlmodel import select as sqlselect

        from app.core.db import engine
        from app.models.db import ProviderConfig
        from app.services.credential_sources import touch_source
        from app.services.source_controls_rev import reserve_source_writes

        manual: list[tuple[Any, tuple[bool, int]]] = []
        with Session(engine) as session:
            reserve_source_writes(session)
            for cfg in session.exec(
                sqlselect(ProviderConfig).where(col(ProviderConfig.enabled))
            ).all():
                if not (cfg.api_key or cfg.session_cookie):
                    continue
                source = touch_source(
                    session,
                    provider_id=cfg.provider_id,
                    account_id=cfg.account_id or "default",
                    source_id=f"config:{cfg.provider_id}:{cfg.account_id or 'default'}",
                    source_type="config",
                    source_label="Manual configuration",
                )
                values = SimpleNamespace(
                    provider_id=cfg.provider_id,
                    account_id=cfg.account_id,
                    api_key=cfg.api_key,
                    session_cookie=cfg.session_cookie,
                    oai_sc_cookie=cfg.oai_sc_cookie,
                )
                manual.append((values, (source.enabled, source.priority)))
            session.commit()
        return manual

    @staticmethod
    def _load_source_snapshot() -> tuple[
        dict[tuple[str, str], dict[str, tuple[bool, int]]],
        dict[tuple[str, str], dict[str, tuple[str, datetime | None]]],
        int | None,
    ]:
        """Source preferences, source health and the global poll interval; runs in a thread."""
        from sqlmodel import Session
        from sqlmodel import select as sqlselect

        from app.core.db import engine
        from app.models.db import CredentialSource, SystemConfig

        preferences: dict[tuple[str, str], dict[str, tuple[bool, int]]] = {}
        state: dict[tuple[str, str], dict[str, tuple[str, datetime | None]]] = {}
        interval: int | None = None
        with Session(engine) as session:
            for row in session.exec(sqlselect(CredentialSource)).all():
                key = (row.provider_id, row.account_id)
                preferences.setdefault(key, {})[row.source_id] = (row.enabled, row.priority)
                state.setdefault(key, {})[row.source_id] = (row.health, row.next_retry_at)
            sys_cfg = session.exec(sqlselect(SystemConfig)).first()
            if sys_cfg and sys_cfg.default_poll_interval_seconds:
                interval = sys_cfg.default_poll_interval_seconds
        return preferences, state, interval

    async def sync_collectors(  # noqa: PLR0915 — known-debt: smart-collector lifecycle, refactor tracked separately
        self, *, force: bool = False
    ):
        """Synchronize active SmartCollectors with discovered accounts.

        Throttled to run at most once every 60 seconds to avoid redundant
        TokenCache lookups on every /api/limits request. Config mutations
        pass ``force=True`` so an enable/disable takes effect immediately
        instead of waiting out the throttle.
        """
        if not force and self._sync_throttled():
            return
        async with self._sync_lock:
            # Re-check inside lock to avoid double-sync when multiple requests
            # are waiting on the lock simultaneously.
            if not force and self._sync_throttled():
                return
            try:
                db_configs, has_manual_credentials = await asyncio.to_thread(
                    self._load_provider_config_snapshot
                )

                # Sync manual tokens to cache to survive reloads/restarts. This
                # writes (``touch_source``), so it runs after the config snapshot
                # is complete: a busy database here must never leave
                # ``db_configs`` partial, because a provider missing from it is
                # treated as unconfigured and gets a blanket ``default`` collector.
                if has_manual_credentials:
                    try:
                        async with manual_config_lock():
                            manual = await asyncio.to_thread(self._touch_manual_config_sources)
                            for cfg, preference in manual:
                                await self._sync_manual_config_to_cache(cfg, preference)
                    except Exception as e:
                        logger.warning("Could not sync manual provider credentials: %s", e)

                # A claude.ai session in the server's own environment: cached under the
                # account Claude proved it belongs to, or proven in the background.
                try:
                    from app.services.claude_server_sources import sync_env_source

                    await sync_env_source(self)
                except Exception:
                    logger.warning("Could not sync the Claude environment session", exc_info=True)

                # Health recorded while the snapshot is read in a thread is newer than it.
                self._health_since_load = []
                (
                    source_preferences,
                    source_state,
                    global_poll_interval,
                ) = await asyncio.to_thread(self._load_source_snapshot)

            except Exception as e:
                # Without the saved configs every provider looks unconfigured and
                # would get a blanket ``default`` collector whose cards nothing
                # retires. Keep the current collectors and retry shortly
                # (``last_sync_time`` is deliberately left alone).
                logger.warning("Could not load provider configs from DB; keeping collectors: %s", e)
                self._health_since_load = None
                self._sync_retry_at = time.time() + 5.0
                return
            self._sync_retry_at = 0.0
            # A saved configuration is an explicit opt-in boundary. If every
            # account is disabled or archived, credentials arriving from a
            # sidecar must not silently reactivate collection under a newly
            # discovered identity.
            inactive_providers = {
                provider_id
                for provider_id, accounts in db_configs.items()
                if accounts
                and not any(cfg.enabled and not cfg.archived for cfg in accounts.values())
            }
            self.credential_source_preferences = source_preferences
            self._credential_source_state = source_state
            recorded, self._health_since_load = self._health_since_load or [], None
            for provider_id, fresh in recorded:
                self._apply_source_health(provider_id, fresh)
            await self.reconcile_token_cache_from_durable_tags()

            # 1. Ensure Default/Static collectors are present
            for p_id, (cls, name, ttl) in self.collector_registry.items():
                if p_id in inactive_providers:
                    self.smart_collectors.pop(f"{p_id}:default", None)
                    continue
                # For default collector, we look for account_id="default"
                provider_acc_configs = db_configs.get(p_id, {})
                db_cfg = provider_acc_configs.get("default")

                if db_cfg is not None and not db_cfg.enabled:
                    # Remove existing collector if it was previously running
                    self.smart_collectors.pop(f"{p_id}:default", None)
                    continue
                if db_cfg is None and provider_acc_configs:
                    # Config rows exist but none is the "default" sentinel —
                    # collection is account-keyed (wizard-created emails).
                    # Spawning a blanket default here would shadow step 2's
                    # per-account `enabled` checks and keep collecting after
                    # the user disables the only account.
                    self.smart_collectors.pop(f"{p_id}:default", None)
                    continue
                effective_ttl = (
                    db_cfg.poll_interval_seconds
                    if db_cfg and db_cfg.poll_interval_seconds
                    else global_poll_interval or ttl
                )
                key = f"{p_id}:default"
                db_label = db_cfg.account_label if db_cfg else None
                if key not in self.smart_collectors:
                    logger.info(f"Spawning default collector for {p_id}")
                    collector_instance = cls(account_label=db_label)
                    if not collector_instance.CREDENTIALS_KEYED_BY_ACCOUNT_ID:
                        # Display identity may be resolved during collection,
                        # but credentials and auth-failure tracking remain on
                        # the default source slot.
                        collector_instance.credential_account_id = "default"
                    # Apply user strategy ordering/toggles if configured
                    if db_cfg and db_cfg.strategies:
                        collector_instance.apply_strategy_config(db_cfg.strategies)
                    self.smart_collectors[key] = SmartCollector(
                        collector=collector_instance,
                        collector_name=name,
                        ttl=effective_ttl,
                    )
                else:
                    sc = self.smart_collectors[key]
                    if effective_ttl != sc.ttl:
                        sc.ttl = effective_ttl
                    # Propagate updated account_label from ProviderConfig
                    if sc.collector.account_label != db_label:
                        sc.collector.account_label = db_label
                    # Propagate updated strategy config
                    new_strategies = db_cfg.strategies if db_cfg else None
                    if sc.collector.user_strategies != new_strategies:
                        sc.collector.apply_strategy_config(new_strategies)

            # 2. Discover active dynamic collectors from TokenCache
            active_accounts = await token_cache.get_all_active_accounts()
            active_keys = set()

            # Identity-pending sources are intentionally absent from the
            # aggregate account cache so they cannot render as "default".
            # Run a dedicated verifier regardless of whether a normal default
            # collector exists: that collector may already have a resolved
            # display identity and therefore read another credential slot.
            for p_id, (cls, name, ttl) in self.collector_registry.items():
                if p_id in inactive_providers:
                    self.smart_collectors.pop(verifier_key(p_id), None)
                    continue
                pending_sources = await token_cache.get_pending_sources(p_id)
                has_pending_source = any(
                    is_sidecar_source(source)
                    and source.get("credential_origin")
                    and source.get("identity_pending") is True
                    for source in pending_sources
                )
                key = verifier_key(p_id)
                if not has_pending_source:
                    self.smart_collectors.pop(key, None)
                    continue
                active_keys.add(key)
                if key in self.smart_collectors:
                    continue
                full_name = f"{name} (identity pending)"
                collector_instance = cls(account_id="default")
                collector_instance.credential_account_id = "default"
                self.smart_collectors[key] = SmartCollector(
                    collector=collector_instance,
                    collector_name=full_name,
                    ttl=ttl,
                )
                logger.info("Spawning identity-verification collector for %s", p_id)

            for p_id, acc_id, acc_name in active_accounts:
                if p_id in self.collector_registry:
                    if p_id in inactive_providers:
                        self.smart_collectors.pop(f"{p_id}:{acc_id}", None)
                        continue
                    default_key = f"{p_id}:default"
                    default_collector = self.smart_collectors.get(default_key)
                    # Skip only the cache entry whose slot the default collector
                    # actually reads. Its display identity can differ from that
                    # credential slot when LatestUsage restores a durable id.
                    default_credential_account_id = None
                    if default_collector is not None:
                        default_credential_account_id = (
                            getattr(
                                default_collector.collector,
                                "credential_account_id",
                                None,
                            )
                            or default_collector.collector.account_id
                            or "default"
                        )
                    if default_collector is not None and acc_id == default_credential_account_id:
                        continue
                    cls, name, ttl = self.collector_registry[p_id]

                    # For dynamic account, check for specific override OR fallback to default provider override
                    provider_acc_configs = db_configs.get(p_id, {})
                    if (
                        acc_id == "default"
                        and provider_acc_configs
                        and "default" not in provider_acc_configs
                    ):
                        # Config rows exist but none is the default sentinel —
                        # collection is account-keyed. The sidecar can still
                        # stamp a literal "default" into the token cache
                        # (`_gemini_account_email` / `_ag_account_email`
                        # fallbacks); spawning {pid}:default here would keep
                        # collecting after the user disabled the only account.
                        self.smart_collectors.pop(f"{p_id}:default", None)
                        continue
                    own_cfg = provider_acc_configs.get(acc_id)
                    db_cfg = own_cfg or provider_acc_configs.get("default")

                    if db_cfg is not None and not db_cfg.enabled:
                        # Remove existing dynamic collector and its stale cards
                        self.smart_collectors.pop(f"{p_id}:{acc_id}", None)
                        continue
                    effective_ttl = (
                        db_cfg.poll_interval_seconds
                        if db_cfg and db_cfg.poll_interval_seconds
                        else global_poll_interval or ttl
                    )

                    # Prioritize the account's *own* DB label, then acc_name from cache.
                    # The provider-wide ``default`` row may supply enabled/poll/strategy
                    # fallbacks, but its label names a different account — borrowing it
                    # stamps this account's cards with someone else's email.
                    db_label = own_cfg.account_label if own_cfg else None
                    final_label = db_label or acc_name

                    key = f"{p_id}:{acc_id}"
                    active_keys.add(key)
                    if key not in self.smart_collectors:
                        full_name = f"{name} ({final_label or acc_id[:6]})"
                        logger.info(f"Spawning dynamic collector for {p_id} account {acc_id}")
                        collector_instance = cls(account_id=acc_id, account_label=final_label)
                        # Apply user strategy ordering/toggles if configured
                        if db_cfg and db_cfg.strategies:
                            collector_instance.apply_strategy_config(db_cfg.strategies)
                        self.smart_collectors[key] = SmartCollector(
                            collector=collector_instance,
                            collector_name=full_name,
                            ttl=effective_ttl,
                        )
                    else:
                        sc = self.smart_collectors[key]
                        if effective_ttl != sc.ttl:
                            sc.ttl = effective_ttl
                        if sc.collector.account_label != final_label:
                            sc.collector.account_label = final_label
                        # Propagate updated strategy config
                        new_strategies = db_cfg.strategies if db_cfg else None
                        if sc.collector.user_strategies != new_strategies:
                            sc.collector.apply_strategy_config(new_strategies)

            # 3. Prune collectors whose accounts disappeared from the token cache
            stale_keys = [
                key
                for key in self.smart_collectors
                if not key.endswith(":default") and key not in active_keys
            ]
            for key in stale_keys:
                logger.info(f"Removing stale collector for {key}")
                self.smart_collectors.pop(key, None)
            self.last_sync_time = time.time()

    async def _get_client(self) -> httpx.AsyncClient:
        """Get or create a persistent httpx client."""
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                timeout=30.0, event_hooks={"response": [token_cache.observe_response]}
            )
        return self._client

    async def close(self):
        """Close the internal HTTP client."""
        if self._client:
            await self._client.aclose()
            self._client = None

    async def _sync_manual_config_to_cache(self, r, preference: tuple[bool, int] = (True, 0)):
        """Helper to push a single ProviderConfig into the token cache."""
        from app.core.utils import IdentityExtractor

        all_tokens = {}

        # Handle API Key (OAuth Token)
        if r.api_key:
            # Strip Bearer prefix if present
            token_val = r.api_key
            if token_val.lower().startswith("bearer "):
                token_val = token_val[7:].strip()

            if r.provider_id == "xai":
                # A manually saved xAI token is the access bearer only.
                all_tokens["xai_access"] = token_val
            else:
                all_tokens["oauth_token"] = token_val
                # These collectors read the credential from the api_key slot.
                if r.provider_id in (
                    "opencode",
                    "ollama",
                    "minimax",
                    "kimi_coding",
                    "deepseek",
                    "openrouter",
                    "zai",
                    "kimi_api",
                    "kimi_k2",
                ):
                    all_tokens["api_key"] = token_val
            if r.provider_id == "chatgpt":
                acc_id = IdentityExtractor.get_openai_account_id_from_jwt(token_val)
                if acc_id:
                    all_tokens["account_id"] = acc_id

        # Handle Session Cookie
        if r.session_cookie:
            # Map generic session_cookie to all common provider-specific keys
            all_tokens.update(
                {
                    "session_cookie": r.session_cookie,
                    "cookie_session": r.session_cookie,
                    "cookie_sessionKey": r.session_cookie,
                    "cookie___Secure-next-auth.session-token": r.session_cookie,
                }
            )
            # OpenCode's console handshake uses both auth and console_session.
            # Scope the extra slot to the provider that reads it.
            if r.provider_id == "opencode":
                all_tokens["console_session"] = r.session_cookie

        # Handle oai-sc service-credential cookie (ChatGPT only)
        if r.provider_id == "chatgpt" and r.oai_sc_cookie:
            all_tokens["cookie_oai-sc"] = r.oai_sc_cookie

        if all_tokens:
            source_id = f"config:{r.provider_id}:{r.account_id or 'default'}"
            enabled, priority = preference
            await token_cache.store(
                r.provider_id,
                all_tokens,
                account_id=r.account_id or "default",
                source="config",
                source_id=source_id,
                source_metadata={
                    "source_type": "config",
                    "source_label": "Manual configuration",
                    "enabled": enabled,
                    "priority": priority,
                },
            )

    async def collect_all(self) -> list[dict[str, Any]]:
        """
        Collect all limits across all active accounts.

        Implements a single-flight pattern: if a collection cycle is already
        in progress, concurrent callers wait for it and share the same result
        instead of triggering redundant parallel collections.

        The lock is held only for the brief check/register of the Future so
        that followers can immediately join the in-flight work rather than
        blocking behind it.
        """
        async with self._collect_lock:
            if self._collect_future is not None and not self._collect_future.done():
                # A collection is already running — grab the future and join it
                future = self._collect_future
                is_leader = False
            else:
                # Register a new future before releasing the lock so any
                # concurrent callers that arrive now will find it and wait
                future = asyncio.get_running_loop().create_future()
                self._collect_future = future
                is_leader = True
        # Lock released; only the leader drives the collection

        if is_leader:
            try:
                result = await self._do_collect()
                if not future.done():
                    future.set_result(result)
            except asyncio.CancelledError:
                if not future.done():
                    future.cancel()
                raise
            except BaseException as e:
                if not future.done():
                    future.set_exception(e)
                raise

        return await future

    async def _do_collect(self) -> list[dict[str, Any]]:
        """Execute one collection cycle across all active collectors."""
        # Ensure we have collectors for all current accounts
        await self.sync_collectors()

        client = await self._get_client()

        active_keys = list(self.smart_collectors.keys())
        # Wrap each in a Task so we can harvest partial results on global timeout.
        # Each task also has its own 25s per-collector timeout in
        # _collect_with_semaphore, so the 45s here is a safety net for the
        # combined latency of the queue under semaphore contention.
        tasks = [
            asyncio.create_task(self._collect_with_semaphore(key, client)) for key in active_keys
        ]
        done, pending = await asyncio.wait(tasks, timeout=45.0)
        if pending:
            logger.error(
                "Global collector timeout reached after 45s: "
                f"{len(pending)} task(s) still running, harvesting {len(done)} completed."
            )
            for t in pending:
                t.cancel()
            await asyncio.gather(*pending, return_exceptions=True)

        results: list[Any] = []
        for t in tasks:
            if t.cancelled():
                results.append(asyncio.CancelledError())
            elif (exc := t.exception()) is not None:
                results.append(exc)
            else:
                results.append(t.result())

        flattened = []
        outcomes: list[dict[str, Any]] = []
        for i, res in enumerate(results):
            key = active_keys[i]
            smart = self.smart_collectors.get(key)
            provider_id = getattr(getattr(smart, "collector", None), "PROVIDER_ID", None)
            account_id = getattr(getattr(smart, "collector", None), "account_id", None) or "default"
            failed = isinstance(res, (Exception, asyncio.CancelledError))
            state = "failed" if failed else (smart.last_collection_state if smart else "failed")
            # A pending verifier has no proven account identity yet. Its
            # failure must not be attributed to the shared server:<provider>
            # contribution under `default` (which may belong to another
            # credential or an archived account).
            if is_verifier_key(key) and account_id == "default":
                if failed:
                    logger.debug(
                        "Identity-pending collection failed for %s; no account outcome recorded",
                        scrub_log(provider_id),
                    )
                continue
            # The verifier is not the server's own credential: once it has adopted a proven
            # email its state must not be recorded against that account's server outcome.
            if not is_verifier_key(key):
                outcomes.append(
                    {
                        "provider_id": provider_id,
                        "account_id": account_id,
                        # The *contribution* source ("the server collected this card"), which
                        # LatestUsageContribution/accumulator key on. Not a credential id: which
                        # credential answered is stamped on its CredentialSource row
                        # (last_success_at / is_active), see ``_record_source_health``.
                        "source_id": f"server:{provider_id}",
                        "state": state,
                        # The accounts the cards name, which can differ from the collector's.
                        "card_accounts": sorted(
                            {str(c.get("account_id")) for c in res if c.get("account_id")}
                        )
                        if isinstance(res, list)
                        else [],
                        # Why a failed/skipped source goes stale; shown on the card.
                        "reason": (
                            "collection timed out"
                            if isinstance(res, asyncio.CancelledError)
                            else f"collection raised {type(res).__name__}"
                            if failed
                            else (smart.last_collection_reason if smart else "")
                        ),
                    }
                )
            if failed:
                logger.error(f"Unexpected error from collector {active_keys[i]}: {res}")
                continue
            if isinstance(res, list):
                flattened.extend(res)

        logger.info(
            f"Collected {len(flattened)} total cards from {len(active_keys)} active accounts"
        )
        self.last_collection_outcomes = outcomes
        return flattened

    async def _collect_with_semaphore(
        self, key: str, client: httpx.AsyncClient
    ) -> list[dict[str, Any]]:
        """Run a single collector with semaphore/timeout protection."""
        health_updates: dict[str, str] = {}
        async with self._semaphore:
            collector = self.smart_collectors[key].collector
            provider_id = getattr(collector, "PROVIDER_ID", None)
            account_id = (
                getattr(collector, "credential_account_id", None)
                or getattr(collector, "account_id", None)
                or "default"
            )
            result = await self._collect_with_source_failover(key, client, health_updates)
        # Release the shared semaphore before doing synchronous DB I/O.
        if isinstance(provider_id, str) and isinstance(account_id, str):
            fresh = await asyncio.to_thread(
                self._record_source_health, provider_id, account_id, health_updates
            )
            self._apply_source_health(provider_id, fresh or [])
            # ``_source_memory`` marks a collector fed by stored sources, which tries
            # none inside its poll interval or a backoff.
            if not health_updates and key.endswith(":default") and key not in self._source_memory:
                # No cache-backed source was tried, so the default collector used
                # credentials the server host found itself (env var).
                # A cache hit or skipped collection never exercised the credential, so it
                # must not be stamped as a fresh success (or an attempt): register the row,
                # but only record an outcome when the credential was actually used.
                used = self.smart_collectors[key].last_collection_state not in ("cached", "skipped")
                await asyncio.to_thread(
                    self._record_server_sources,
                    provider_id,
                    getattr(collector, "account_id", None) or "default",
                    self._result_health(
                        result,
                        empty_allowed=bool(getattr(collector, "successful_empty_result", False)),
                    )
                    if used
                    else None,
                )
        return result

    @staticmethod
    def _result_health(result: list[dict[str, Any]], *, empty_allowed: bool = False) -> str:
        """Collapse a collector result into the per-source health vocabulary.

        A collector that legitimately reports nothing (``successful_empty_result``) is not
        failing when it does.
        """
        if not result and empty_allowed:
            return "healthy"
        if any(
            card.get("data_source") != "error"
            and card.get("remaining") != "ERR"
            and not card.get("error_type")
            for card in result
        ):
            return "healthy"
        if any(card.get("error_type") in {"auth_failed", "invalid_api_key"} for card in result):
            return "auth_failed"
        return "unavailable"

    @staticmethod
    def _record_server_sources(provider_id: str, account_id: str, health: str | None) -> None:
        """Register (and stamp) the env/file credentials that actually fed this collection.

        ``health=None`` registers/prunes the rows without recording an outcome (the result
        came from cache or the collection was skipped, so nothing was verified).

        Server-discovered credentials never enter the token cache, so without a row they
        are invisible to the credential views and leave no evidence for data-health
        checks. Best-effort: provenance must never break a collection.
        """
        try:
            from sqlmodel import Session

            from app.core.db import engine
            from app.services.credential_provider import CredentialProvider
            from app.services.credential_sources import (
                prune_server_sources,
                record_source_result,
                register_server_source,
                server_source_id,
            )
            from app.services.source_controls_rev import reserve_source_writes

            effective = CredentialProvider.get_credentials(provider_id).sources
            origins = [
                origin
                for origin in CredentialProvider.server_credential_origins(provider_id)
                # Runway's own files (the GitHub device-login token) count too: they are
                # credentials the server uses, and evidence for the account they serve.
                if origin["managed"] or any(effective.get(k) == "server" for k in origin["keys"])
            ]
            with Session(engine) as session:
                reserve_source_writes(session)
                for origin in origins:
                    row = register_server_source(
                        session,
                        provider_id=provider_id,
                        account_id=account_id,
                        source_type=origin["source_type"],
                        label=origin["label"],
                        token_types=origin["keys"],
                    )
                    if health is not None:
                        record_source_result(row, health)
                    session.add(row)
                prune_server_sources(
                    session,
                    provider_id,
                    {server_source_id(provider_id, o["source_type"], o["label"]) for o in origins},
                )
                session.commit()
        except Exception:
            # Never break a collection over provenance, but don't hide a persistent failure
            # (locked DB, registry problem) either: without this, server-source provenance
            # would silently never appear.
            logger.warning(
                "Could not record server credential sources for %s",
                scrub_log(provider_id),
                exc_info=True,
            )

    @staticmethod
    def _read_sidecar_keep_alive(
        sidecar_id: str, provider_id: str | None = None
    ) -> tuple[bool | None, bool | None]:
        """``(reported, desired)`` keep-alive for *sidecar_id*; None = unknown / no override.

        With a *provider_id*, that login's own report / override wins over the sidecar-level ones.
        """
        if not sidecar_id:
            return None, None
        try:
            from sqlmodel import Session

            from app.core.db import engine
            from app.models.db import SidecarRegistry

            with Session(engine) as session:
                row = session.get(SidecarRegistry, sidecar_id)
                if row is None:
                    return None, None
                if provider_id is None:
                    return row.keep_alive, row.keep_alive_desired
                return keep_alive_for(
                    provider_id,
                    reported=row.keep_alive,
                    desired=row.keep_alive_desired,
                    reported_providers=parse_provider_flags(row.keep_alive_providers),
                    desired_providers=parse_provider_flags(row.keep_alive_desired_providers),
                )
        except Exception:
            logger.debug("Could not read keep-alive for sidecar", exc_info=True)
            return None, None

    @staticmethod
    def _read_keep_alive_fleet_default() -> bool:
        """The fleet-wide "keep-alive on for all sidecars" default (Settings → System)."""
        try:
            from sqlmodel import Session, select

            from app.core.db import engine
            from app.models.db import SystemConfig

            with Session(engine) as session:
                cfg = session.exec(select(SystemConfig)).first()
                return bool(cfg and cfg.sidecar_keep_alive_default)
        except Exception:
            logger.debug("Could not read the keep-alive fleet default", exc_info=True)
            return False

    async def _renewal_wait_reason(self, provider_id: str | None, candidate: dict[str, Any]) -> str:
        """What a stale card should say about an expired login its machine must renew.

        Read at skip time (a rare path) rather than cached at sync, so a Fleet toggle shows
        up on the very next poll instead of one collector sync later.
        """
        if provider_id not in KEEP_ALIVE_PROVIDERS:
            return "waiting for its machine to renew it"
        reported, desired = await asyncio.to_thread(
            self._read_sidecar_keep_alive, candidate.get("sidecar_id") or "", provider_id
        )
        if reported is True:
            return (
                "its machine's keep-alive hasn't renewed it — check the sidecar log, "
                "or log in again with the CLI"
            )
        fleet_default = (
            desired is None
            and reported is False
            and await asyncio.to_thread(self._read_keep_alive_fleet_default)
        )
        if desired is True or fleet_default:
            # Already switched on (in Fleet, or fleet-wide); the sidecar just hasn't checked in.
            return (
                "keep-alive is switched on for its machine and applies on the sidecar's "
                "next check-in"
            )
        return (
            "waiting for its machine to renew it; run the sidecar with --keep-alive "
            "(or turn it on in Fleet) to automate"
        )

    @staticmethod
    def awaiting_machine_renewal(
        provider_id: str, candidate: dict[str, Any], all_candidates: list[dict[str, Any]]
    ) -> bool:
        """An expired rotating-provider login that a machine's CLI owns and will renew."""
        tokens = candidate.get("tokens") or {}
        if not has_refresh_credential(tokens):
            return False  # nothing will renew it: let the real call report it dead
        if not machine_owns_credential(
            provider_id, tokens, all_candidates, merged_source=candidate.get("sidecar_id")
        ):
            return False
        exp = IdentityExtractor.exp_from_tokens(tokens)
        return exp is not None and exp <= time.time()

    @staticmethod
    def _access_token_expired(candidate: dict[str, Any]) -> bool:
        """Whether this bundle's access token is already past its expiry.

        Dates the bearer the collector is about to send, via the shared
        ``exp_from_tokens`` resolver (access JWT ``exp`` first, then a stored
        ``expiry_date``) — the same clock ``awaiting_machine_renewal`` trusts.
        A bundle with nothing parseable counts as live: an opaque token may be
        perfectly good, and demoting it on a guess would reorder credentials on
        no evidence.
        """
        exp = IdentityExtractor.exp_from_tokens(candidate.get("tokens") or {})
        return exp is not None and exp <= time.time()

    @classmethod
    async def _due_for_verification(
        cls, identity_verification: bool, provider_id: str, candidates: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        if not identity_verification:
            return candidates
        return await asyncio.to_thread(cls._due_verification_candidates, provider_id, candidates)

    @classmethod
    async def _note_unverified(
        cls, identity_verification: bool, provider_id: str, attempted: list[dict[str, Any]]
    ) -> None:
        if identity_verification and attempted:
            await asyncio.to_thread(cls._note_verification_tries, provider_id, attempted)

    @staticmethod
    def _due_verification_candidates(
        provider_id: str, candidates: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        """Pending sources whose backoff has elapsed, oldest-due first, capped per cycle."""
        from datetime import UTC, datetime

        from sqlmodel import Session

        from app.core.db import engine
        from app.services.credential_tags import PendingCredentialTagRepo

        with Session(engine) as session:
            schedule = PendingCredentialTagRepo.get_verify_schedule(
                session, provider_id=provider_id
            )
        now = datetime.now(UTC)
        floor = datetime.min.replace(tzinfo=UTC)
        due: list[tuple[datetime, dict[str, Any]]] = []
        for candidate in candidates:
            key = (
                candidate.get("sidecar_id") or LOCAL_SIDECAR_ID,
                candidate.get("credential_origin"),
            )
            at = schedule.get(key)  # type: ignore[arg-type]
            if at is not None and at > now:
                continue
            due.append((at or floor, candidate))
        due.sort(key=lambda item: item[0])
        return [candidate for _, candidate in due[:MAX_VERIFICATIONS_PER_CYCLE]]

    @staticmethod
    def _note_verification_tries(provider_id: str, attempted: list[dict[str, Any]]) -> None:
        """Tries that left a source pending: schedule each one's next attempt."""
        from sqlmodel import Session

        from app.core.db import engine
        from app.services.credential_tags import PendingCredentialTagRepo

        for candidate in attempted:
            sidecar_id = candidate.get("sidecar_id") or LOCAL_SIDECAR_ID
            origin = candidate.get("credential_origin")
            if not isinstance(sidecar_id, str) or not isinstance(origin, str):
                continue
            # One session per source: a failing write loses that source's backoff only.
            try:
                with Session(engine) as session:
                    PendingCredentialTagRepo.record_verify_attempt(
                        session,
                        sidecar_id=sidecar_id,
                        provider_id=provider_id,
                        credential_origin=origin,
                    )
                    session.commit()
            except Exception:
                logger.exception(
                    "Could not schedule the next identity verification for %s source %s",
                    scrub_log(provider_id),
                    scrub_log(candidate.get("source_id")),
                )

    @staticmethod
    def _apply_durable_tags(
        provider_ids: list[str],
        candidates_by_provider: dict[str, list[dict[str, Any]]],
        source_id: str | None,
    ) -> list[tuple[str, str, str, str, tuple[bool, int] | None, str | None]]:
        """Re-home source rows to their tagged accounts; return the cache moves to make."""
        from sqlmodel import Session, select

        from app.core.db import engine
        from app.models.db import CredentialSource
        from app.services.credential_tags import CredentialTagRepo, ParkedMapping
        from app.services.source_controls_rev import reserve_source_writes

        moves: list[tuple[str, str, str, str, tuple[bool, int] | None, str | None]] = []
        with Session(engine) as session:
            # Reads precede writes: take the writer first, a read snapshot cannot upgrade.
            reserve_source_writes(session)
            # A durable tag whose target account is archived is *parked*: it
            # resolves the credential but must never move the cached secret
            # into the retired account's slot. The predicate is tag-aware — a
            # redirect tag names an account of its *target* provider.
            parked = ParkedMapping(session, provider_ids)
            for pid in provider_ids:
                candidates = candidates_by_provider[pid]
                for candidate in candidates:
                    candidate_id = candidate.get("source_id")
                    origin = candidate.get("credential_origin")
                    sidecar_id = candidate.get("sidecar_id")
                    if (
                        not is_sidecar_source(candidate)
                        or not isinstance(candidate_id, str)
                        or (source_id is not None and candidate_id != source_id)
                        or not isinstance(origin, str)
                        or not isinstance(sidecar_id, str)
                    ):
                        continue
                    tag = CredentialTagRepo.get(
                        session, provider_id=pid, credential_origin=origin, sidecar_id=sidecar_id
                    )
                    target = tag.account_id if tag else None
                    if (
                        pid in ("anthropic", "anthropic_console")
                        and candidate.get("identity_pending")
                        and tag
                        and tag.set_by == "identity_verification"
                    ):
                        continue
                    if not target or target == "default":
                        continue
                    if parked.is_parked(tag):
                        # Parked on a retired account — leave the cached
                        # credential where it is.
                        continue
                    old_account_id = str(candidate.get("account_id") or "default")
                    source = session.exec(
                        select(CredentialSource).where(
                            CredentialSource.provider_id == pid,
                            CredentialSource.account_id == old_account_id,
                            CredentialSource.source_id == candidate_id,
                        )
                    ).first()
                    existing_target = session.exec(
                        select(CredentialSource).where(
                            CredentialSource.provider_id == pid,
                            CredentialSource.account_id == target,
                            CredentialSource.source_id == candidate_id,
                        )
                    ).first()
                    preference: tuple[bool, int] | None = None
                    if source is not None and old_account_id != target:
                        if existing_target is None:
                            preference = (bool(source.enabled), int(source.priority))
                            source.account_id = target
                            session.add(source)
                        else:
                            # Preserve a target row if legacy data or a future
                            # source-id re-key leaves both rows for one source.
                            preference = (
                                bool(existing_target.enabled),
                                int(existing_target.priority),
                            )
                            existing_target.credential_origin = source.credential_origin
                            existing_target.sidecar_id = source.sidecar_id
                            existing_target.source_type = source.source_type
                            existing_target.source_label = source.source_label
                            session.add(existing_target)
                            session.delete(source)
                    else:
                        preference = (
                            (bool(source.enabled), int(source.priority))
                            if source
                            else (bool(existing_target.enabled), int(existing_target.priority))
                            if existing_target
                            else None
                        )
                    moves.append(
                        (
                            pid,
                            candidate_id,
                            target,
                            old_account_id,
                            preference,
                            candidate.get("credential_generation"),
                        )
                    )
            # Durable tags are authoritative; a failed cache move is retried
            # from this mapping by the next startup or reconciliation pass.
            session.commit()

        return moves

    async def reconcile_token_cache_from_durable_tags(
        self,
        *,
        provider_id: str | None = None,
        source_id: str | None = None,
    ) -> int:
        """Move cached sidecar credentials to accounts named by durable tags.

        Tags commit before the in-memory cache can be updated. Rechecking the
        durable mapping during startup/sync and after promotions closes that
        gap without relying on a later sidecar heartbeat.
        """
        provider_ids = [provider_id] if provider_id else list(self.collector_registry)
        candidates_by_provider: dict[str, list[dict[str, Any]]] = {}
        for pid in provider_ids:
            candidates_by_provider[pid] = await token_cache.get_all_source_descriptors(pid)
        if not any(candidates_by_provider.values()):
            return 0  # nothing cached to re-home: don't take the database writer
        moves = await asyncio.to_thread(
            self._apply_durable_tags, provider_ids, candidates_by_provider, source_id
        )

        for pid, candidate_id, target, old_account_id, preference, generation in moves:
            if not await token_cache.move_source(
                pid,
                old_account_id,
                target,
                candidate_id,
                **({"expected_generation": generation} if generation is not None else {}),
            ):
                continue
            old_preferences = self.credential_source_preferences.get((pid, old_account_id))
            if old_preferences is not None:
                old_preferences.pop(candidate_id, None)
            if preference is not None:
                self.credential_source_preferences.setdefault((pid, target), {})[candidate_id] = (
                    preference
                )
        return len(moves)

    def _record_source_health(
        self, provider_id: str, account_id: str, updates: dict[str, str]
    ) -> list[tuple[str, str, str, datetime | None]]:
        """Write each source's outcome; runs in a thread. See ``_apply_source_health``."""
        if not updates:
            return []

        from sqlmodel import Session, col
        from sqlmodel import select as sqlselect

        from app.core.db import engine
        from app.models.db import CredentialSource
        from app.services.credential_sources import record_source_result
        from app.services.source_controls_rev import reserve_source_writes

        with Session(engine) as session:
            # Reads precede writes: take the writer first, a read snapshot cannot upgrade.
            reserve_source_writes(session)
            rows = list(
                session.exec(
                    sqlselect(CredentialSource).where(
                        CredentialSource.provider_id == provider_id,
                        CredentialSource.account_id == account_id,
                        col(CredentialSource.source_id).in_(updates),
                    )
                ).all()
            )
            # ``account_id`` is what the collector was keyed on *before* it ran. A
            # successful identity-pending verification promotes its source to the
            # resolved account mid-attempt (``promote_source_identity``), so the row
            # no longer lives under the pre-run id. A source_id names one credential,
            # so fall back to wherever it is now rather than dropping the update.
            missing = set(updates) - {row.source_id for row in rows}
            if missing:
                rows.extend(
                    session.exec(
                        sqlselect(CredentialSource).where(
                            CredentialSource.provider_id == provider_id,
                            col(CredentialSource.source_id).in_(missing),
                        )
                    ).all()
                )
            fresh: list[tuple[str, str, str, datetime | None]] = []
            for row in rows:
                record_source_result(row, updates[row.source_id])
                session.add(row)
                fresh.append((row.account_id, row.source_id, row.health, row.next_retry_at))
            session.commit()
        return fresh

    def _apply_source_health(
        self, provider_id: str, fresh: list[tuple[str, str, str, datetime | None]]
    ) -> None:
        # Failover reads this cache; waiting for the next sync would re-try a source that
        # just failed for up to a minute. Keyed by the row's own account (a promoted source no
        # longer lives under the collector's pre-run id), the same key the sync loads.
        if self._health_since_load is not None:
            self._health_since_load.append((provider_id, fresh))
        for row_account_id, source_id, health, retry_at in fresh:
            self._credential_source_state.setdefault((provider_id, row_account_id), {})[
                source_id
            ] = (health, retry_at)

    def clear_source_retry(self, provider_id: str, source_id: str) -> None:
        """A re-login ended this source's rest: forget it in the failover cache too."""
        for (provider, _account), states in self._credential_source_state.items():
            if provider == provider_id and source_id in states:
                states[source_id] = (states[source_id][0], None)

    def get_collector_stats(self) -> dict[str, Any]:
        """Get flattened statistics for all active collectors."""
        return {"collectors": [sc.get_stats() for sc in self.smart_collectors.values()]}

    async def collect_one(
        self, provider_id: str, account_id: str | None = None
    ) -> list[dict[str, Any]]:
        """Reset and immediately re-collect a single provider."""
        target_prefix = f"{provider_id}:"
        results: list[dict[str, Any]] = []
        client = await self._get_client()

        # A poll's sync_collectors can add or remove entries while we await.
        for key in list(self.smart_collectors):
            if key.startswith(target_prefix):
                if (
                    account_id is None
                    or key == f"{provider_id}:{account_id}"
                    or (account_id == "default" and key == verifier_key(provider_id))
                ):
                    sc = self.smart_collectors.get(key)
                    if sc is None:
                        continue
                    self.forget_source_memory(key)
                    await sc.reset()
                    try:
                        res = await self._collect_with_semaphore(key, client)
                        if isinstance(res, list):
                            results.extend(res)
                    except Exception as e:
                        logger.error(f"Error collecting {key}: {e}")

        return results

    def create_collector(self, provider_id: str) -> Any:
        """Instantiate a one-off collector for *provider_id* (not added to smart_collectors).

        Used by the debug endpoint to run a collector that is not currently active.
        Returns None if the provider is not registered.
        """
        entry = self.collector_registry.get(provider_id)
        if entry is None:
            return None
        cls, _name, _ttl = entry
        return cls()

    def set_credential_source_preferences(
        self, provider_id: str, account_id: str, preferences: dict[str, tuple[bool, int]]
    ) -> None:
        """Replace the in-memory source preferences for one account."""
        self.credential_source_preferences[(provider_id, account_id)] = preferences

    def set_credential_source_preference(
        self, provider_id: str, account_id: str, source_id: str, enabled: bool, priority: int
    ) -> None:
        """Set one source's in-memory (enabled, priority) without touching its siblings."""
        self.credential_source_preferences.setdefault((provider_id, account_id), {})[source_id] = (
            enabled,
            priority,
        )

    def drop_credential_source_preference(
        self, provider_id: str, account_id: str, source_id: str
    ) -> None:
        """Forget one source's in-memory preference (its row is gone)."""
        preferences = self.credential_source_preferences.get((provider_id, account_id))
        if preferences is not None:
            preferences.pop(source_id, None)

    def clear_credential_source_preferences(self, provider_id: str, account_id: str) -> None:
        """Drop the in-memory source preferences for one account."""
        self.credential_source_preferences.pop((provider_id, account_id), None)

    async def reset_collector(self, provider_id: str, account_id: str | None = None):
        """Reset internal state for specific collector(s)."""
        target_prefix = f"{provider_id}:"

        for key in list(self.smart_collectors):
            if key.startswith(target_prefix):
                if account_id is None or key == f"{provider_id}:{account_id}":
                    sc = self.smart_collectors.get(key)
                    if sc is not None:
                        self.forget_source_memory(key)
                        await sc.reset()

    def get_supported_strategies(self, provider_id: str) -> list[dict]:
        """
        Return the list of supported strategies for a given provider.
        Each entry: {"id": str, "label": str}
        Returns [] if the provider has no declared STRATEGIES.
        """
        entry = self.collector_registry.get(provider_id)
        if entry is None:
            return []
        cls, _name, _ttl = entry
        strategies = getattr(cls, "STRATEGIES", {})
        result = []
        for s_id, entry in strategies.items():
            if len(entry) >= 2:
                label = entry[0]
                result.append({"id": s_id, "label": label})
        return result


# Global instance
collector_manager = CollectorManager()
manager = collector_manager
