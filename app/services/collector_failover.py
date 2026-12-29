"""Source failover for CollectorManager.

Move-only extract of candidate discovery, ordering, and the failover loop.
Publication and identity binding stay on CollectorManager.
"""

import asyncio
import logging
import time
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

import httpx

from app.core.utils import error_card, scrub_log
from app.services.collector_github_identity import github_login_mismatch
from app.services.credential_sources import is_sidecar_source
from app.services.source_memory import SourceMemory, credential_fingerprint
from app.services.source_outcome import source_outcome
from app.services.token_cache import token_cache

if TYPE_CHECKING:
    from app.services.smart_collector import SmartCollector

logger = logging.getLogger(__name__)

IDENTITY_VERIFIER_SUFFIX = ":identity-pending"

# Shared by every source attempt of one collector in one cycle.
SOURCE_BUDGET_SECONDS = 25.0


def is_verifier_key(key: str) -> bool:
    """Whether a smart-collector key is an identity-verification run (not a credential)."""
    return key.endswith(IDENTITY_VERIFIER_SUFFIX)


class CollectorFailover:
    """Candidate discovery, ordering, and the source-failover loop.

    CollectorManager keeps the registry, preference state, health stamping,
    and the Claude publication/identity cluster this loop calls back into.
    """

    # smart-collector key -> what its sources' polls remember (set up by CollectorManager)
    _source_memory: dict[str, SourceMemory]

    def __getattr__(self, name: str) -> Any:
        """Methods that stay on CollectorManager are reached through the subclass.

        Declaring ``__getattr__`` tells the type checker those callbacks exist
        without shadowing them: instance and subclass lookup still wins.
        """
        raise AttributeError(name)

    @staticmethod
    async def source_candidates(
        provider_id: object, account_id: object, identity_verification: bool
    ) -> list[dict[str, Any]]:
        if not isinstance(provider_id, str) or not isinstance(account_id, str):
            return []
        if identity_verification:
            # Pending bundles may sit in a slot other than ``default`` (Anthropic keys them
            # by source id); each carries its ``account_slot``.
            return await token_cache.get_pending_sources(provider_id)
        slot_candidates = await token_cache.get_source_candidates(provider_id, account_id)
        if account_id != "default":
            return slot_candidates
        # Sidecar ingest files bundles under the resolved identity, never under
        # ``default``. Without this sweep a default collector finds nothing,
        # silently degrades to a single unpinned ``collect()`` (no cross-source
        # failover, merged-cache reads only) — the 2026-10-02 Antigravity
        # incident, where a dead merged token was served while a live source
        # bundle sat unused under its identity slot. Identity-pending rows from
        # the sweep are dropped by the pending filter in the caller.
        # Two separate cache reads with no shared lock between them: a push
        # that lands in between appears in exactly one of the two sets (never
        # a duplicate pin), and the dedupe below only covers ids present in
        # both snapshots.
        swept = await token_cache.get_account_source_candidates(provider_id)
        # Defensive: the two lookups are slot-scoped today, but if some future
        # path files the same source_id under both the default slot and an
        # identity slot, failover must not attempt that bundle twice.
        seen = {candidate["source_id"] for candidate in slot_candidates}
        return slot_candidates + [
            candidate for candidate in swept if candidate["source_id"] not in seen
        ]

    def ordered_candidates(
        self,
        provider_id: str,
        account_id: str,
        candidates: list[dict[str, Any]],
        *,
        include_resting: bool = False,
    ) -> list[dict[str, Any]]:
        """Drop disabled sources and order the rest for failover.

        A bundle whose access token is already dead cannot answer this poll, so
        it goes behind every live (or undatable) bundle even when the operator
        ranked it first: priority orders usable credentials, it must not hand
        the first attempt to a credential that is known dead and can only
        reject the call (#474). Freshness only splits candidates into
        live-then-expired; within each group the configured (priority,
        source_id) order still decides.

        Preferences are keyed by each candidate's own ``account_slot`` — where
        the bundle was filed (the resolved identity) — falling back to the
        requesting collector's ``account_id`` when that slot has no row for
        the source, so a preference set from e.g. the default account view
        still applies to candidates the sweep brought in.
        """

        def candidate_preference(candidate: dict[str, Any]) -> tuple[bool, int] | None:
            source_id = candidate["source_id"]
            slot = candidate.get("account_slot") or account_id
            keys = [(provider_id, slot)]
            if slot != account_id:
                keys.append((provider_id, account_id))
            for key in keys:
                row = self.credential_source_preferences.get(key, {})
                if source_id in row:
                    return row[source_id]
            return None

        def candidate_enabled(candidate: dict[str, Any]) -> bool:
            preference = candidate_preference(candidate)
            if preference is not None:
                return bool(preference[0])
            return bool(candidate.get("enabled", True))

        def candidate_priority(candidate: dict[str, Any]) -> int:
            preference = candidate_preference(candidate)
            if preference is not None:
                return int(preference[1])
            return int(candidate.get("priority", 0))

        def candidate_state(candidate: dict[str, Any]) -> tuple[str, datetime | None]:
            slot = candidate.get("account_slot") or account_id
            for key in ((provider_id, slot), (provider_id, account_id)):
                state = self._credential_source_state.get(key, {}).get(candidate["source_id"])
                if state is not None:
                    return state
            return ("healthy", None)

        ordered = [candidate for candidate in candidates if candidate_enabled(candidate)]
        ordered.sort(
            key=lambda candidate: (
                self._access_token_expired(candidate),
                candidate_priority(candidate),
                bool(
                    provider_id == "anthropic"
                    and not candidate.get("tokens", {}).get("oauth_token")
                ),
                candidate["source_id"],
            )
        )
        # A source whose last attempt was rejected rests between retries (15 min doubling to
        # 6 h), so it stops costing an upstream call at the head of every cycle. When the rest
        # is over it is simply due: it is tried in its normal place, and a success brings it
        # back while another failure doubles the rest. (Demoting it instead would starve it —
        # failover stops at the first source that works.) The last credential standing is
        # never starved: if every candidate is resting, the best one is still probed.
        now = datetime.now(UTC)

        def resting(candidate: dict[str, Any]) -> bool:
            retry_at = candidate_state(candidate)[1]
            if retry_at is None:
                return False
            return (retry_at if retry_at.tzinfo else retry_at.replace(tzinfo=UTC)) > now

        if include_resting:
            return ordered  # a probe looks at every enabled source, rested or not
        awake = [candidate for candidate in ordered if not resting(candidate)]
        return awake or ordered[:1]

    @staticmethod
    async def _attempt_source(
        smart: "SmartCollector",
        client: httpx.AsyncClient,
        timeout: float,
        source: tuple[str, str, str],
    ) -> list[dict[str, Any]] | None:
        """One source's collection; ``None`` when it crashed or ran out of time."""
        try:
            return await asyncio.wait_for(smart.collect(client), timeout=timeout)
        except Exception as e:
            # A timeout cancels SmartCollector.collect before it records a state.
            smart.set_collection_state(
                "failed",
                "collection timed out"
                if isinstance(e, TimeoutError)
                else f"collection raised {type(e).__name__}",
            )
            logger.exception(
                "Credential source collection failed for %s/%s (%s)", *map(scrub_log, source)
            )
            return None

    async def _settle_unpublished_state(
        self,
        smart: "SmartCollector",
        provider_id: str,
        renewal_candidate: dict[str, Any] | None,
        attempted: bool,
    ) -> None:
        """Keep a cycle that published nothing from reading as a complete snapshot."""
        if attempted:
            # A rejected or unusable attempt proves nothing about which cards still exist.
            # Any other state is the attempt's own, and says more than a skipped source.
            if smart.last_collection_state == "complete":
                smart.set_collection_state("failed", "no credential source returned usable data")
        elif renewal_candidate is not None:
            # Nothing ran. Say "skipped" so the poller keeps the last good cards, and the
            # server-credential stamping leaves rows alone.
            smart.set_collection_state(
                "skipped",
                "login expired — "
                + await self._renewal_wait_reason(provider_id, renewal_candidate),
            )
        else:
            smart.set_collection_state("failed", "source time budget exhausted")

    def forget_source_memory(self, key: str | None = None) -> None:
        """Let the next collection fetch at once: no poll interval, no 429 backoff.

        For manual collects and resets; ``None`` forgets every collector's.
        """
        if key is None:
            self._source_memory.clear()
        else:
            self._source_memory.pop(key, None)

    def _open_source_memory(
        self, key: str, provider_id: str, account_id: str, candidates: list[dict[str, Any]]
    ) -> tuple[SourceMemory, tuple]:
        """This collector's memory, and the fingerprint of its enabled sources.

        Rested sources count: a new, removed, reordered or changed credential ends the
        poll interval early, a rest running out does not.
        """
        memory = self._source_memory.setdefault(key, SourceMemory())
        ordered = self.ordered_candidates(provider_id, account_id, candidates, include_resting=True)
        return memory, tuple(credential_fingerprint(candidate) for candidate in ordered)

    @staticmethod
    def _within_poll_interval(
        smart: "SmartCollector",
        memory: SourceMemory,
        fingerprint: tuple,
        identity_verification: bool,
    ) -> list[dict[str, Any]] | None:
        """The last publication while it is fresh; ``None`` means fetch again."""
        # A verifier has its own schedule (``_due_for_verification``), not a poll interval.
        fresh = (
            None
            if identity_verification
            else memory.fresh_cycle(fingerprint, smart.ttl, time.time())
        )
        if fresh is None:
            memory.forget_cycle()
            return None
        smart.set_collection_state("cached", "fresh cache hit")
        return smart.cached_copy(*fresh)

    @staticmethod
    def _note_backoff(
        smart: "SmartCollector", memory: SourceMemory, candidate: dict[str, Any]
    ) -> None:
        """Keep a 429 the attempt ran into past the next reset."""
        backoff = smart.rate_limit_window()
        if isinstance(backoff, float):
            memory.limit(candidate, time.time() + backoff)

    @staticmethod
    def _remember_publication(
        smart: "SmartCollector",
        memory: SourceMemory,
        fingerprint: tuple,
        candidate: dict[str, Any],
        cards: list[dict[str, Any]],
    ) -> None:
        if smart.last_collection_state in ("complete", "partial"):
            memory.remember_success(fingerprint, candidate, cards, time.time())

    @staticmethod
    def _rate_limited_result(
        smart: "SmartCollector",
        memory: SourceMemory,
        candidates: list[dict[str, Any]],
        failure: list[dict[str, Any]] | None,
    ) -> list[dict[str, Any]] | None:
        """What to show when a cycle published nothing because of a 429 backoff.

        ``None`` leaves the cycle's own result: no source is backing off, or another
        source failed for a different reason, which the card should say.
        """
        now = time.time()
        backing_off, wait = memory.limited(candidates, now)
        if not backing_off or any(
            card.get("error_type") != "rate_limited" for card in failure or []
        ):
            return None
        smart.set_collection_state("failed", "provider rate limited")
        last_good = memory.last_good(candidates, now)
        if last_good is not None:
            return smart.cached_copy(*last_good)
        if failure:
            return failure
        msg = f"{wait / 60:.1f}m" if wait >= 60 else f"{wait:.0f}s"
        return [
            error_card(
                smart.collector_name,
                "⏳",
                f"Rate Limited (429) - Try in {msg}",
                error_type="rate_limited",
                provider_id=getattr(smart.collector, "PROVIDER_ID", None),
            )
        ]

    async def _attempt_pool(
        self, provider_id: object, account_id: str, identity_verification: bool
    ) -> list[dict[str, Any]]:
        """The stored sources this collector may try."""
        if not isinstance(provider_id, str):
            return []
        candidates = await self.source_candidates(provider_id, account_id, identity_verification)
        # A regular default collector must not race the verifier for pending
        # sources. The dedicated collector sees only pending sidecar bundles.
        return [
            candidate
            for candidate in candidates
            if bool(candidate.get("identity_pending")) == identity_verification
        ]

    async def _collect_unsourced(
        self, key: str, smart: "SmartCollector", client: httpx.AsyncClient
    ) -> list[dict[str, Any]]:
        """A collector with no stored source: ``SmartCollector`` keeps its own TTL and backoff."""
        if self._source_memory.pop(key, None) is not None:
            # The sources are gone: their state must not answer for another credential.
            await smart.reset()
        return await asyncio.wait_for(smart.collect(client), timeout=SOURCE_BUDGET_SECONDS)

    async def _bind_source_identity(
        self,
        smart: "SmartCollector",
        provider_id: str,
        account_id: str,
        candidate: dict[str, Any],
        cache_slot: str,
        result: list[dict[str, Any]],
    ) -> list[dict[str, Any]] | None:
        """Bind a default source to the identity its own attempt proved.

        ``None`` lets the result be published; otherwise it is what to publish instead.
        """
        if not (
            account_id == "default"
            and is_sidecar_source(candidate)
            and candidate.get("credential_origin")
        ):
            return None
        collector = smart.collector
        # A provider may learn a stable identity only after calling its
        # upstream API (Antigravity userinfo is one example). Bind that
        # identity to the exact source used for this successful attempt.
        # Never infer it from another account's historical usage.
        resolved_id = getattr(collector, "account_id", None)
        if not (
            isinstance(resolved_id, str)
            and resolved_id.strip()
            and resolved_id.strip().lower() != "default"
        ):
            # Let an unresolved source call its API so it can prove its
            # identity, but never publish an unidentified quota card into
            # the shared default account history.
            await self._preview_unresolved_source(provider_id, candidate, result)
            # Keep going: a source that works but cannot name its account must not
            # starve the other pending sources of their own verification.
            smart.set_collection_state("skipped", "account identity is not verified yet")
            return []
        if not await self.promote_source_identity(
            provider_id,
            account_id,
            candidate["source_id"],
            resolved_id,
            cache_account_id=cache_slot,
            **self._source_proof_kwargs(collector),
        ) and (
            rejection_reason := await asyncio.to_thread(
                self._promotion_rejection_reason, provider_id, candidate, collector
            )
        ):
            return self._discard_stale_source_result(smart, rejection_reason)
        return None

    async def _switched_account(
        self,
        provider_id: str,
        account_id: str,
        candidate: dict[str, Any],
        collector: Any,
    ) -> str | None:
        """Why nothing may be published under this account: the login behind it changed."""
        if await self._cookie_switched_account(provider_id, account_id, candidate, collector):
            # The browser now holds a different account than the one this source is tagged
            # to: the tag is gone and the source is pending again.
            return "the browser switched accounts"
        if await github_login_mismatch(self, provider_id, account_id, candidate, collector):
            return "the token belongs to another GitHub login"
        return None

    async def _collect_with_source_failover(
        self,
        key: str,
        client: httpx.AsyncClient,
        health_updates: dict[str, str],
    ) -> list[dict[str, Any]]:
        smart = self.smart_collectors[key]
        collector = smart.collector
        provider_id = getattr(collector, "PROVIDER_ID", None)
        account_id = (
            getattr(collector, "credential_account_id", None)
            or getattr(collector, "account_id", None)
            or "default"
        )
        default_account_label = getattr(collector, "account_label", None)
        identity_verification = is_verifier_key(key)
        candidates = await self._attempt_pool(provider_id, account_id, identity_verification)
        if not candidates or not isinstance(provider_id, str):
            if identity_verification:
                return []
            return await self._collect_unsourced(key, smart, client)

        # Ownership is judged against every source of the account (a pasted config
        # bundle can hold a machine's refresh secret), including ones filtered out below.
        all_candidates = list(candidates)
        memory, fingerprint = self._open_source_memory(key, provider_id, account_id, candidates)
        candidates = await self._due_for_verification(
            identity_verification,
            provider_id,
            self.ordered_candidates(provider_id, account_id, candidates),
        )
        if not candidates:
            memory.forget_cycle()
            if not identity_verification:
                # The collector still holds the previous poll's state; without this an
                # empty "complete" result would reconcile the account's cards away.
                smart.set_collection_state("skipped", "every credential source is disabled")
            return []

        cached = self._within_poll_interval(smart, memory, fingerprint, identity_verification)
        if cached is not None:
            return cached

        successful_result: list[dict[str, Any]] | None = None
        last_kept_failure_result: list[dict[str, Any]] | None = None
        renewal_candidate: dict[str, Any] | None = None  # set when a source was skipped
        attempted: list[dict[str, Any]] = []
        deadline = asyncio.get_running_loop().time() + SOURCE_BUDGET_SECONDS
        await smart.reset()
        for index, candidate in enumerate(candidates):
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                break
            self.reset_attempt_identity(collector, account_id, default_account_label)
            if self.awaiting_machine_renewal(provider_id, candidate, all_candidates):
                # An idle CLI let its access token lapse. The machine renews it (the server
                # must not: rotating its refresh token would sign that CLI out), so calling
                # the API now could only 401 and flag a healthy login as revoked. No health
                # update: the row keeps its last real outcome and reads "expired".
                logger.info(
                    "Skipping %s/%s source %s: expired, waiting for its machine to renew it",
                    scrub_log(provider_id),
                    scrub_log(account_id),
                    scrub_log(candidate["source_id"]),
                )
                renewal_candidate = candidate
                continue
            if memory.is_limited(candidate, time.time()):
                # Its 429 backoff is still running; another source may be tried.
                continue
            # Only before a real attempt: a source skipped above must not wipe the
            # state an earlier attempt of this cycle recorded.
            if attempted:
                await smart.reset()
            cache_slot = candidate.get("account_slot") or account_id
            attempted.append(candidate)
            async with token_cache.using_source(
                provider_id, cache_slot, candidate["source_id"]
            ) as attempt:
                result = await self._attempt_source(
                    smart, client, remaining, (provider_id, account_id, candidate["source_id"])
                )
            self._note_backoff(smart, memory, candidate)
            if result is None:
                health_updates[candidate["source_id"]] = "unavailable"
                continue
            # A failed fetch may still carry cached or partial usable cards; fail over only
            # when the response has no usable card at all (the on-demand source probe
            # classifies with the same rule).
            outcome = source_outcome(
                result,
                bool(attempt["auth_failed"]),
                bool(getattr(collector, "successful_empty_result", False)),
            )
            # Keep the last useful failure card if a later source fails silently.
            if outcome == "auth_failed":
                health_updates[candidate["source_id"]] = "auth_failed"
                last_kept_failure_result = result or last_kept_failure_result
                continue
            if outcome == "degraded":
                # An optional request or a refresh retry may return 401/403 even
                # though the collector produced usable quota. Keep the data;
                # preserve the partial failure for the source diagnostics.
                health_updates[candidate["source_id"]] = "degraded"
            if outcome == "unavailable":
                # Any failed attempt that did not trigger the auth_failed short-circuit
                # (e.g. missing_config, api_error, or empty response) is functionally down.
                # Note: Transient errors (rate_limited, timeout) trigger failover to try the
                # next candidate; a 429's backoff is kept per source in SourceMemory.
                # The 'unavailable' status persists across polls until overwritten by the next
                # successful collection pass.
                health_updates[candidate["source_id"]] = "unavailable"
                last_kept_failure_result = result or last_kept_failure_result
                continue
            if not identity_verification and (
                switched := await self._switched_account(
                    provider_id, account_id, candidate, collector
                )
            ):
                smart.set_collection_state("skipped", switched)
                continue
            if outcome == "healthy":
                health_updates[candidate["source_id"]] = "healthy"
            withheld = await self._bind_source_identity(
                smart, provider_id, account_id, candidate, cache_slot, result
            )
            if withheld is not None:
                successful_result = withheld
                continue
            if not await self._claude_organization_allows_publication(
                provider_id, collector, candidate
            ):
                successful_result = self._discard_stale_source_result(smart)
                continue
            successful_result = self._protect_claude_cards(
                provider_id, collector, candidate, result
            )
            self._remember_publication(smart, memory, fingerprint, candidate, successful_result)
            break
        # Every source tried but not promoted (a promotion deletes its pending row, so
        # noting it is a no-op) is scheduled for a later retry.
        await self._note_unverified(identity_verification, provider_id, attempted)
        if successful_result is not None:
            return successful_result
        limited = self._rate_limited_result(smart, memory, candidates, last_kept_failure_result)
        if limited is not None:
            return limited
        await self._settle_unpublished_state(smart, provider_id, renewal_candidate, bool(attempted))
        return last_kept_failure_result or []
