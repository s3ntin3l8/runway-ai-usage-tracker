"""Idempotent event ingestion.

Writes UsageEvent rows, updates rollups, computes cost_usd from
provider_pricing. The full batch commits as one transaction: either every
new event lands together or none of them do. Per-event savepoints isolate
the harmless IntegrityError raised when a sidecar replays a duplicate, so
duplicates don't poison the surrounding batch.
"""

import json
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app.core.date_utils import parse_iso8601_utc
from app.core.source_apps import CLAUDE_CODE, XAI_CLI
from app.models.db import PendingUsageEvent, ProviderConfig, UsageEvent
from app.models.schemas import UsageEventPush
from app.services import opencode_console_coverage, xai_cloud_coverage
from app.services.account_identity import (
    account_config_provider_id,
    canonical_account_id,
    is_redirect_source_provider,
    related_account_provider_ids,
)
from app.services.account_merges import resolve_merged_account
from app.services.cost_calculator import is_aggregate_event_id
from app.services.credentials.tags import CredentialTagRepo, ParkedMapping
from app.services.maintenance.event_cost import resolve_event_cost
from app.services.maintenance.known_repositories import KnownRepositories
from app.services.maintenance.reasoning_double_count import is_raw_release
from app.services.maintenance.side_call_labels import (
    SIDE_CALL_PROVIDER,
    SessionKey,
    label_side_calls,
)
from app.services.model_normalization import normalize_ag_model
from app.services.period_rollups import update_rollups_for_event
from app.services.worktree_patterns import get_worktree_patterns


@dataclass
class IngestResult:
    events_received: int = 0
    events_inserted: int = 0
    events_duplicate: int = 0
    events_refreshed: int = 0
    # Already stored under another account and moved to the pushed one.
    events_reattributed: int = 0
    windows_closed: int = 0


def _may_be_console_covered(push: UsageEventPush, sidecar_id: str | None) -> bool:
    """A sidecar's Go-tier OpenCode event: the one kind the console request log also reports.

    A request routed elsewhere (a different ``raw_provider_id``, e.g. Zen) is not in the Go log.
    """
    return (
        push.provider_id == "opencode"
        and sidecar_id != opencode_console_coverage.CONSOLE_SIDECAR_ID
        and push.raw_provider_id in (None, "opencode-go")
    )


def _may_be_xai_cloud_covered(push: UsageEventPush, sidecar_id: str | None) -> bool:
    """A sidecar Grok CLI event from the unified (Cursor-issued) login.

    Only that login's requests are listed in the Cursor dashboard; a direct xAI login's origin uses
    the ``path:`` scheme and its events are never superseded.
    """
    return (
        push.provider_id == "xai"
        and push.source_app == XAI_CLI
        and sidecar_id != xai_cloud_coverage.CLOUD_SIDECAR_ID
        and (push.credential_origin or "").startswith("file:")
    )


# Everything a re-attributed row takes from the re-push. Identity columns
# (id, provider_id, event_id, sidecar_id — the same by construction) stay.
_REFRESHED_FIELDS = tuple(
    name
    for name in UsageEvent.model_fields
    if name not in ("id", "provider_id", "event_id", "sidecar_id")
)


# These fields follow the winning record in the transcript extractor. Identity
# and context from the first record, in particular the timestamp, stay put.
_STREAMED_FIELDS = (
    "tokens_input",
    "tokens_output",
    "tokens_cache_read",
    "tokens_cache_create",
    "tokens_cache_create_1h",
    "tokens_cache_create_5m",
    "tokens_reasoning",
    "speed",
    "service_tier",
    "stop_reason",
    "tools_json",
    "tool_calls",
    "web_search_requests",
    "web_fetch_requests",
    "cost_reported_usd",
)
_COST_FIELDS = (
    "cost_usd",
    "cost_estimated_usd",
    "cost_input",
    "cost_output",
    "cost_cache_read",
    "cost_cache_create",
)


def _is_streamed_transcript(push: UsageEventPush) -> bool:
    return (
        push.streamed_usage
        and push.provider_id == "anthropic"
        and push.source_app == CLAUDE_CODE
        and push.kind == "message"
    )


def _is_login_switch(existing: UsageEvent, incoming: UsageEvent) -> bool:
    """Both accounts were read from the host's own login, so neither corrects the other.

    An operator tag, and ``default`` becoming a real identity, still move the row.
    A unified Grok login is a login of its own even though a tag names it: its
    replay must not take over what the host's earlier login made.
    """
    if existing.attribution_source != "local" or "default" in (
        existing.account_id,
        incoming.account_id,
    ):
        return False
    if incoming.attribution_source == "local":
        return True
    origin = incoming.credential_origin or ""
    return (
        incoming.provider_id == "xai"
        and origin.startswith("file:")
        and existing.credential_origin != origin
    )


def _is_unified_grok(push: UsageEventPush) -> bool:
    """An event of a unified Grok login, whose origin alone carries the ``file:`` scheme."""
    return push.provider_id == "xai" and (push.credential_origin or "").startswith("file:")


def _is_hermes_event(push: UsageEventPush) -> bool:
    return push.event_id.startswith("hermes|")


# Providers whose client can hold several keys and switch between them (Hermes'
# credential pool for OpenCode Go), so the host's reported account is not proof.
POOLED_KEY_PROVIDERS: frozenset[str] = frozenset({"opencode"})


def redirect_push(push: UsageEventPush, target_provider_id: str, account_id: str) -> UsageEventPush:
    """Re-home an event onto an account of a related provider (operator tag).

    Hermes reports raw Gemini ids (``gemini-3-pro-preview``) that match no
    seeded row once the event is stored under Antigravity, so re-bucket them
    with the target provider's normalizer. Gemini-CLI events arrive already
    normalized and keep their model id.
    """
    update: dict[str, str | None] = {
        "provider_id": target_provider_id,
        "account_id": account_id,
        "account_source": "tag",
    }
    if target_provider_id == "antigravity" and push.model_id and _is_hermes_event(push):
        update["model_id"] = normalize_ag_model(push.model_id, "", {})
    return push.model_copy(update=update)


class EventIngestor:
    def __init__(self, session: Session) -> None:
        self.session = session

    def _resolve_identityless_account(
        self,
        push: UsageEventPush,
        sidecar_id: str | None,
        parked: ParkedMapping,
        cache: dict[str, set[str]],
    ) -> tuple[str, str] | None:
        """The account an identity-less event belongs to, and where it came from.

        An operator tag wins: it is the explicit choice, and it is what the
        "Unassigned usage" card writes when the operator assigns the held-back
        events. Only when no tag applies does the host's own native identity
        for the provider or a related provider answer (#931, #954).

        ``None`` means the event is held back for the operator.
        """
        mapped_tag = CredentialTagRepo.get(
            self.session,
            provider_id=push.provider_id,
            credential_origin=push.credential_origin
            or CredentialTagRepo.provider_origin(push.provider_id),
            sidecar_id=sidecar_id,
        )
        if mapped_tag is not None and not parked.is_parked(mapped_tag):
            return mapped_tag.account_id, "tag"
        # A unified Grok login (``file:`` origin) waits for its own verification:
        # another login on the host does not answer for it.
        if _is_unified_grok(push):
            return None
        native = self._native_identity_account(push.provider_id, sidecar_id, parked, cache)
        if native:
            return native, "local"
        return None

    def _native_identity_account(
        self,
        provider_id: str,
        sidecar_id: str | None,
        parked: ParkedMapping,
        cache: dict[str, set[str]],
    ) -> str | None:
        """The account this host's own native collector reported for a provider.

        A credential the sidecar found is filed under the account it resolved
        to, so that row is the machine's own answer to "which account is
        this provider on *this* host". It is the only host-scoped identity
        available for an event that names a provider but not an account — a
        Hermes event is billed to the account of the upstream it called, and
        the sidecar only ever learns the provider.

        When the event provider has no native accounts, use the union of
        accounts from related providers on the same host. Resolve only a
        single account that is active under the provider that reported it.

        ``cache`` keeps one lookup per provider for the whole batch.
        """
        from app.services.credentials.sources import sidecar_native_accounts

        def accounts_for(source_provider_id: str) -> set[str]:
            if source_provider_id not in cache:
                cache[source_provider_id] = sidecar_native_accounts(
                    self.session, source_provider_id, sidecar_id
                )
            return cache[source_provider_id]

        accounts_by_provider = {provider_id: accounts_for(provider_id)}
        if not accounts_by_provider[provider_id]:
            accounts_by_provider = {
                related_id: accounts_for(related_id)
                for related_id in related_account_provider_ids(
                    account_config_provider_id(provider_id)
                )
            }
        accounts = set().union(*accounts_by_provider.values())
        if len(accounts) != 1:
            return None
        if self._pooled_provider_has_other_accounts(provider_id, accounts, cache):
            return None

        candidate = accounts.pop()
        if any(
            candidate in reported_accounts and parked.is_parked_account(source_provider, candidate)
            for source_provider, reported_accounts in accounts_by_provider.items()
        ):
            return None
        return candidate

    def _pooled_provider_has_other_accounts(
        self, provider_id: str, native: set[str], cache: dict[str, set[str]]
    ) -> bool:
        """True when a pooling client may be using an account this host did not report.

        Hermes can hold several OpenCode Go keys and switch between them, but the
        sidecar reports only the key it finds on disk. A second account pasted in
        Settings is therefore invisible to ``sidecar_native_accounts``, and the
        reported one would be credited with every event. When the provider has more
        enabled accounts than the host reported, the event is held for assignment.
        """
        config_provider = account_config_provider_id(provider_id)
        if config_provider not in POOLED_KEY_PROVIDERS:
            return False
        key = f"configured:{config_provider}"
        if key not in cache:
            rows = self.session.exec(
                select(ProviderConfig.account_id).where(
                    ProviderConfig.provider_id == config_provider,
                    ProviderConfig.enabled == True,  # noqa: E712 — SQLModel needs the ==
                    ProviderConfig.archived == False,  # noqa: E712
                )
            ).all()
            cache[key] = {canonical_account_id(row) for row in rows if row != "default"}
        return bool(cache[key] - native)

    def _merged_account(
        self, provider_id: str, account_id: str, cache: dict[tuple[str, str], str]
    ) -> str:
        """The account a claimed id stands for: a merged-away id names its destination.

        ``default`` is no claim of an account, so a recorded merge of it does not
        take in new unattributed events.

        ``cache`` keeps one lookup per provider and account for the whole batch.
        """
        account = canonical_account_id(account_id)
        if account == "default":
            return account
        key = (account_config_provider_id(provider_id), account)
        if key not in cache:
            cache[key] = resolve_merged_account(self.session, *key)
        return cache[key]

    def _redirect_target(
        self,
        provider_id: str,
        sidecar_id: str | None,
        redirects: dict[str, tuple[str, str] | None],
        parked: ParkedMapping,
        merged: dict[tuple[str, str], str],
    ) -> tuple[str, str] | None:
        """Where the operator's redirect tag sends this provider's events, if anywhere.

        A parked target account is retired, so nothing is re-homed onto it: the
        push keeps its own provider and falls through to the identity-less
        branch, where the parked mapping holds it for assignment instead.

        ``redirects`` keeps one tag lookup per provider for the whole batch.
        """
        if provider_id not in redirects:
            tag = CredentialTagRepo.get_redirect(
                self.session, provider_id=provider_id, sidecar_id=sidecar_id
            )
            # get_redirect only returns tags with a target set.
            redirects[provider_id] = (
                (tag.target_provider_id, tag.account_id)
                if tag is not None and tag.target_provider_id
                else None
            )
        redirect = redirects[provider_id]
        if redirect is None:
            return None
        target_provider_id, target_account = redirect
        target_account = self._merged_account(target_provider_id, target_account, merged)
        if parked.is_parked_account(target_provider_id, target_account):
            return None
        return target_provider_id, target_account

    def _drop_pending_copies(self, push: UsageEventPush) -> None:
        """Remove the pending copies of an event that is now stored.

        An event held back for assignment can resolve later — the operator
        tags the provider, or the host's native identity answers. Its pending
        copy is then stale: the "Unassigned usage" card would keep listing an
        event that is already counted, and a later assignment would move a
        row that is already stored.

        Every copy goes, not just the pushing host's: ``usage_events`` holds
        one row per ``(provider_id, event_id)``, so a copy another host
        pushed for the same event is stale for the same reason.
        """
        for row in self.session.exec(
            select(PendingUsageEvent).where(
                PendingUsageEvent.provider_id == push.provider_id,
                PendingUsageEvent.event_id == push.event_id,
            )
        ).all():
            self.session.delete(row)

    def _console_covers(
        self,
        push: UsageEventPush,
        sidecar_id: str | None,
        cache: dict[str, opencode_console_coverage.Coverage],
        account_id: str,
        *,
        known: bool | None = True,
    ) -> bool:
        """Whether the OpenCode console log already lists this sidecar event's request.

        ``known=None`` derives it: an account other than ``default`` names an account.
        """
        if not _may_be_console_covered(push, sidecar_id):
            return False
        if "coverage" not in cache:
            cache["coverage"] = opencode_console_coverage.console_coverage(self.session)
        if known is None:
            known = canonical_account_id(account_id) != "default"
        return cache["coverage"].covers(
            account_id, int(parse_iso8601_utc(push.ts).timestamp() * 1000), account_known=known
        )

    def _xai_cloud_covers(
        self,
        push: UsageEventPush,
        sidecar_id: str | None,
        cache: dict[str, xai_cloud_coverage.Coverage],
        account_id: str,
        *,
        known: bool | None = True,
    ) -> bool:
        """Whether the Grok cloud ledger already lists this sidecar event's request."""
        if not _may_be_xai_cloud_covered(push, sidecar_id):
            return False
        if "coverage" not in cache:
            cache["coverage"] = xai_cloud_coverage.cloud_coverage(self.session)
        if known is None:
            known = canonical_account_id(account_id) != "default"
        return cache["coverage"].covers(
            account_id, int(parse_iso8601_utc(push.ts).timestamp() * 1000), account_known=known
        )

    def ingest(
        self,
        pushes: list[UsageEventPush],
        *,
        sidecar_id: str | None = None,
        sidecar_version: str | None = None,
    ) -> IngestResult:
        """Ingest a batch of usage event pushes into ``usage_events`` and rollups.

        The caller must already hold the SQLite writer reservation (see
        ``app.services.source_controls_rev.reserve_source_writes``) as the
        first statement of the transaction, because ``ingest`` reads before it
        inserts and a prior WAL read snapshot cannot upgrade once another
        connection commits.

        ``ingest`` commits the transaction on success (and rolls back on
        error), which releases that reservation. Older events of a directory that
        reported a new repository name are then relabelled in commits of their
        own (``KnownRepositories.relabel_history``). Callers with further database
        work afterwards must commit if needed and call
        ``reserve_source_writes`` again before their next read.
        """
        result = IngestResult(events_received=len(pushes))
        raw_release = is_raw_release(sidecar_version)
        redirects: dict[str, tuple[str, str] | None] = {}
        # A mapping onto an archived account is *parked*: it resolves the
        # credential, but nothing may be stamped on the retired account — not
        # a card, not a usage event. The predicate is tag-aware: a redirect
        # tag names an account of its *target* provider, so its parked-ness
        # is looked up there.
        parked = ParkedMapping(self.session, [push.provider_id for push in pushes])
        # One native-identity lookup per provider for the whole batch.
        native_accounts: dict[str, set[str]] = {}
        # One merge-record lookup per provider and account for the whole batch.
        merged: dict[tuple[str, str], str] = {}
        # One read per batch: the patterns, and what this host reported before.
        repositories = KnownRepositories(
            self.session, sidecar_id or "local", pushes, get_worktree_patterns(self.session)
        )
        console_cache: dict[str, opencode_console_coverage.Coverage] = {}
        xai_cache: dict[str, xai_cloud_coverage.Coverage] = {}
        # The Claude Code sessions this batch wrote to: a side call has no working
        # directory of its own and takes its session's label once the batch is in.
        label_sessions: set[SessionKey] = set()
        try:
            for push in pushes:
                if push.reasoning_split is None and raw_release:
                    # Stamped on the push so a held-back copy keeps it.
                    push = push.model_copy(update={"reasoning_split": False})
                claimed = self._merged_account(push.provider_id, push.account_id, merged)
                if self._console_covers(
                    push, sidecar_id, console_cache, claimed, known=None
                ) or self._xai_cloud_covers(push, sidecar_id, xai_cache, claimed, known=None):
                    result.events_duplicate += 1
                    continue
                if is_redirect_source_provider(push.provider_id):
                    redirect = self._redirect_target(
                        push.provider_id, sidecar_id, redirects, parked, merged
                    )
                    if redirect is not None:
                        target_provider_id, target_account = redirect
                        is_default = push.account_source == "default" or (
                            push.account_source is None
                            and canonical_account_id(push.account_id) == "default"
                        )
                        # 'tag' events for a different account keep their source provider.
                        if is_default or (
                            push.account_source == "tag"
                            and self._merged_account(target_provider_id, push.account_id, merged)
                            == target_account
                        ):
                            if (
                                self.session.exec(
                                    select(UsageEvent.id).where(
                                        UsageEvent.provider_id == push.provider_id,
                                        UsageEvent.event_id == push.event_id,
                                    )
                                ).first()
                                is not None
                            ):
                                # Source-side check only: a row already stored under the
                                # target provider is caught later by the unique index
                                # (IntegrityError -> _reconcile_duplicate).
                                # Already stored under the source provider (e.g.
                                # history from before the redirect); don't double-count.
                                result.events_duplicate += 1
                                continue
                            push = redirect_push(push, target_provider_id, target_account)
                ts = parse_iso8601_utc(push.ts)
                # Same canonical form the card path uses (resolve_account_id),
                # so a mixed-case email from a sidecar can't split an account
                # into an events-only twin of its quota card. A merged-away id
                # resolves to its destination, so a machine still claiming it
                # neither recreates the account nor pulls moved events back.
                account_id = self._merged_account(push.provider_id, push.account_id, merged)
                existing: UsageEvent | None = None

                if push.account_source == "default" or (
                    push.account_source is None and account_id == "default"
                ):
                    # Identity-less event providers have no credential origin
                    # in their event stream. Their explicit provider mapping
                    # is the available identity signal. Resolve it at ingest
                    # time as well as in the sidecar so a saved mapping takes
                    # effect immediately, even with a stale hint cache.
                    #
                    # A *parked* mapping — one whose account is archived — does
                    # not name an account to bill: the event is held for
                    # assignment instead of being stamped on the account the
                    # operator retired.
                    identity = self._resolve_identityless_account(
                        push, sidecar_id, parked, native_accounts
                    )
                    if identity:
                        account_id = self._merged_account(push.provider_id, identity[0], merged)
                        push = push.model_copy(
                            update={"account_id": account_id, "account_source": identity[1]}
                        )
                        # The event is no longer waiting for an assignment: drop
                        # any pending copy, so the "Unassigned usage" card stops
                        # listing an event that is already counted.
                        self._drop_pending_copies(push)
                        # A tag or native identity put the event on an account the console
                        # or the Grok cloud ledger reads: its copy is already counted.
                        if self._console_covers(
                            push, sidecar_id, console_cache, account_id
                        ) or self._xai_cloud_covers(push, sidecar_id, xai_cache, account_id):
                            result.events_duplicate += 1
                            continue
                    else:
                        existing = self._stored_event(push.provider_id, push.event_id)
                        if existing is None:
                            self._upsert_pending(push, sidecar_id, ts, result)
                            continue
                        # An unresolved replay can update usage for its original
                        # account, but cannot move it or create a pending copy.
                        if not _is_streamed_transcript(push):
                            result.events_duplicate += 1
                            continue
                        account_id = existing.account_id
                elif _is_unified_grok(push):
                    # The sidecar's hint resolved it: drop the copy that was held
                    # while the login was still being verified.
                    self._drop_pending_copies(push)

                if push.kind == "error":
                    ev = UsageEvent(
                        provider_id=push.provider_id,
                        account_id=account_id,
                        attribution_source=push.account_source or "unknown",
                        credential_origin=push.credential_origin,
                        sidecar_id=sidecar_id or "local",
                        source_app=push.source_app or push.provider_id,
                        event_id=push.event_id,
                        ts=ts,
                        kind="error",
                        # store the error tag in stop_reason
                        stop_reason=push.error_reason,
                        raw_json=push.raw_json,
                        raw_provider_id=push.raw_provider_id,
                    )
                    if self._try_insert_event(ev):
                        result.events_inserted += 1
                    else:
                        self._reconcile_duplicate(
                            self._stored_event(ev.provider_id, ev.event_id), ev, result
                        )
                    continue  # error events don't roll up

                # PAYG accounts prefer a provider-reported amount (e.g. an
                # OpenCode log value); subscription accounts, and any account
                # whose model has a resolvable price row, use the computed
                # estimate. An account with no resolvable price row at all
                # falls back to the reported cost rather than billing
                # $0.00 for an unseeded model — see resolve_event_cost.
                # Components stay pricing-derived either way.
                billing_type = self._billing_type(push.provider_id, account_id)
                ev = UsageEvent(
                    provider_id=push.provider_id,
                    account_id=account_id,
                    attribution_source=push.account_source or "unknown",
                    credential_origin=push.credential_origin,
                    sidecar_id=sidecar_id or "local",
                    # The client app that made the call. provider_id names the
                    # upstream provider billed, which several client apps share,
                    # so the fallback keeps old sidecars (that report no app)
                    # grouped the same way the pre-column rows were backfilled.
                    source_app=push.source_app or push.provider_id,
                    event_id=push.event_id,
                    ts=ts,
                    kind=push.kind,
                    model_id=push.model_id,
                    session_id=push.session_id,
                    turn_id=push.turn_id,
                    query_source=push.query_source,
                    request_id=push.request_id,
                    cwd=push.cwd,
                    # Derive the project label server-side (single source of truth)
                    # so all providers normalise the same way regardless of sidecar.
                    # Worktree/tmp cwds collapse to the project root (rule 1); the
                    # per-session subfolder-drift fix runs offline in
                    # scripts/consolidate_session_projects.py. A telemetry side
                    # call carries neither a cwd nor a repository: it is labelled
                    # from its session after the batch (label_side_calls).
                    #
                    # The client may name the git repository its working directory
                    # belongs to — it resolves that on its own host, because the
                    # server never reads the client's filesystem. That name wins:
                    # two checkouts of one repository group together even when
                    # their folders are named differently. Without it, the
                    # name the directory reported before is the label, else the
                    # folder's own name (KnownRepositories.label).
                    project=repositories.label(push),
                    project_ref=push.project_ref,
                    git_branch=push.git_branch,
                    tools_json=(json.dumps(push.tool_names) if push.tool_names else None),
                    subagent_type=push.subagent_type,
                    tokens_input=push.tokens_input,
                    tokens_output=push.tokens_output,
                    tokens_cache_read=push.tokens_cache_read,
                    tokens_cache_create=push.tokens_cache_create,
                    tokens_cache_create_1h=push.tokens_cache_create_1h,
                    tokens_cache_create_5m=push.tokens_cache_create_5m,
                    tokens_reasoning=push.tokens_reasoning,
                    reasoning_split=None
                    if push.reasoning_split is None
                    else int(push.reasoning_split),
                    cost_reported_usd=push.cost_usd,
                    stop_reason=push.stop_reason,
                    tool_calls=push.tool_calls,
                    latency_ms=push.latency_ms,
                    raw_json=push.raw_json,
                    raw_provider_id=push.raw_provider_id,
                    effort=push.effort,
                    speed=push.speed,
                    service_tier=push.service_tier,
                    entrypoint=push.entrypoint,
                    app_version=push.app_version,
                    web_search_requests=push.web_search_requests,
                    web_fetch_requests=push.web_fetch_requests,
                )
                if ev.provider_id == SIDE_CALL_PROVIDER and ev.session_id:
                    label_sessions.add((ev.account_id, ev.session_id))
                if existing is None:
                    self._price_event(ev, billing_type)
                    if self._try_insert_event(ev):
                        # Rollups share the outer transaction with the event.
                        update_rollups_for_event(self.session, ev)
                        result.events_inserted += 1
                        continue
                    existing = self._stored_event(ev.provider_id, ev.event_id)

                self._reconcile_duplicate(
                    existing,
                    ev,
                    result,
                    billing_type=billing_type,
                    streamed=_is_streamed_transcript(push),
                )
            label_side_calls(self.session, label_sessions)
        except Exception:
            self.session.rollback()
            raise

        self._commit_batch(repositories)
        return result

    def _commit_batch(self, repositories: KnownRepositories) -> None:
        """Commit the batch, then move the older rows its new repository names apply to."""
        self.session.commit()
        repositories.relabel_history()

    def _billing_type(self, provider_id: str, account_id: str) -> str:
        config = self.session.exec(
            select(ProviderConfig).where(
                ProviderConfig.provider_id == provider_id,
                ProviderConfig.account_id == account_id,
            )
        ).first()
        return config.billing_type if config else "unknown"

    def _price_event(self, ev: UsageEvent, billing_type: str) -> None:
        resolved = resolve_event_cost(
            self.session,
            provider_id=ev.provider_id,
            model_id=ev.model_id,
            ts=ev.ts,
            tokens_input=ev.tokens_input,
            tokens_output=ev.tokens_output,
            tokens_cache_read=ev.tokens_cache_read,
            tokens_cache_create=ev.tokens_cache_create,
            tokens_reasoning=ev.tokens_reasoning,
            tokens_cache_create_1h=ev.tokens_cache_create_1h,
            tokens_cache_create_5m=ev.tokens_cache_create_5m,
            billing_type=billing_type,
            reported_cost=ev.cost_reported_usd,
            standard_tier_only=is_aggregate_event_id(ev.event_id),
            speed=ev.speed,
            service_tier=ev.service_tier,
        )
        ev.cost_usd = resolved.cost_usd
        ev.cost_reported_usd = resolved.cost_reported_usd
        ev.cost_estimated_usd = resolved.cost_estimated_usd
        ev.cost_input = resolved.breakdown.input
        ev.cost_output = resolved.breakdown.output
        ev.cost_cache_read = resolved.breakdown.cache_read
        ev.cost_cache_create = resolved.breakdown.cache_create

    def _upsert_pending(
        self,
        push: UsageEventPush,
        sidecar_id: str | None,
        ts: datetime,
        result: IngestResult,
    ) -> None:
        sidecar = sidecar_id or "local"
        row = self.session.exec(
            select(PendingUsageEvent).where(
                PendingUsageEvent.provider_id == push.provider_id,
                PendingUsageEvent.event_id == push.event_id,
                PendingUsageEvent.sidecar_id == sidecar,
            )
        ).first()
        payload = json.dumps(push.model_dump(mode="json"), separators=(",", ":"), sort_keys=True)
        # The Fleet review groups and searches on these copies of the payload's
        # ids; "" is no usable id, the same as a missing one, so it is NULL.
        # (The model's write hook derives the same values from payload_json.)
        session_id = push.session_id or None
        model_id = push.model_id or None
        if row is None:
            self.session.add(
                PendingUsageEvent(
                    provider_id=push.provider_id,
                    event_id=push.event_id,
                    sidecar_id=sidecar,
                    ts=ts,
                    payload_json=payload,
                    session_id=session_id,
                    model_id=model_id,
                )
            )
            result.events_inserted += 1
        else:
            if _is_streamed_transcript(push):
                stored = json.loads(row.payload_json)
                if push.tokens_output <= stored.get("tokens_output", 0):
                    payload = row.payload_json
                    # The stored payload stays, so its ids do too.
                    session_id, model_id = row.session_id, row.model_id
                else:
                    # The pending record will be promoted with
                    # its first timestamp when assigned.
                    payload = push.model_copy(update={"ts": stored["ts"]}).model_dump_json()
            row.payload_json = payload
            row.session_id = session_id
            row.model_id = model_id
            row.last_seen = datetime.now(UTC)
            self.session.add(row)
            result.events_duplicate += 1

    def _stored_event(self, provider_id: str, event_id: str) -> UsageEvent | None:
        return self.session.exec(
            select(UsageEvent).where(
                UsageEvent.provider_id == provider_id,
                UsageEvent.event_id == event_id,
            )
        ).first()

    def _reconcile_duplicate(
        self,
        existing: UsageEvent | None,
        incoming: UsageEvent,
        result: IngestResult,
        *,
        billing_type: str = "unknown",
        streamed: bool = False,
    ) -> None:
        """Only the original sidecar can move or refresh a stored event."""
        if existing is None or existing.sidecar_id != incoming.sidecar_id:
            result.events_duplicate += 1
            return

        moved = existing.account_id != incoming.account_id
        if moved and _is_login_switch(existing, incoming):
            # The host signed in to another account and re-read old logs. The
            # row stays; a streamed turn may still grow on its own account.
            incoming.account_id = existing.account_id
            billing_type = self._billing_type(existing.provider_id, existing.account_id)
            moved = False
        streamed = (
            streamed
            and existing.kind == "message"
            and existing.source_app in (CLAUDE_CODE, "anthropic")
        )
        grew = streamed and incoming.tokens_output > existing.tokens_output
        if not moved and not grew:
            result.events_duplicate += 1
            return

        fields = _REFRESHED_FIELDS if moved else _STREAMED_FIELDS + _COST_FIELDS
        if streamed:
            # A later record may have a different timestamp. Keep the event
            # on its original day and use pricing effective at that time.
            incoming.ts = existing.ts
            incoming.model_id = existing.model_id
            if not grew:
                # A retag can replay an early record. Move the attribution
                # with the largest usage already seen.
                for field in _STREAMED_FIELDS:
                    setattr(incoming, field, getattr(existing, field))
            self._price_event(incoming, billing_type)

        # Only messages roll up. Use the stored kind before the replacement
        # and the updated kind after it, all in the outer batch transaction.
        if existing.kind == "message":
            update_rollups_for_event(self.session, existing, sign=-1)
        for field in fields:
            setattr(existing, field, getattr(incoming, field))
        self.session.add(existing)
        self.session.flush()
        if existing.kind == "message":
            update_rollups_for_event(self.session, existing)
        if moved:
            result.events_reattributed += 1
        else:
            result.events_refreshed += 1

    def _try_insert_event(self, ev: UsageEvent) -> bool:
        """Insert one event inside its own savepoint.

        Returns True on a new row, False when the ``(provider_id, event_id)``
        unique index rejected the row as already stored (see
        :meth:`_reconcile_duplicate`). The savepoint scope keeps a duplicate from
        invalidating prior events already staged in the outer transaction.
        """
        sp = self.session.begin_nested()
        try:
            self.session.add(ev)
            self.session.flush()
        except IntegrityError:
            sp.rollback()
            return False
        sp.commit()
        return True
