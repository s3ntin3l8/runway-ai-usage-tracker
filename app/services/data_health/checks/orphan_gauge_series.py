"""Data Health `orphan_gauge_series` check — a `latest_usage`/
`quota_snapshots` series for an account with no `provider_configs` row and
no recent event or gauge activity (D9 in the v3.0.0 prod-cleanup audit: a stray
`minimax/default` card, a `github noreply` card). Not every unconfigured
account is orphaned — one that's still posting fresh events or cards just hasn't
been configured *yet*, so `stale_days` gates on recency, not just on a
missing config row. The 30-day default is the minimum age required for a fix;
a smaller diagnostic threshold can surface a non-fixable finding, but cannot
make recent data eligible for deletion or merge.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, union_all
from sqlmodel import Session, col, select

from app.models.db import LatestUsage, ProviderConfig, QuotaSnapshot, UsageEvent
from app.services.data_health.base import (
    AsyncHook,
    Check,
    CheckReport,
    Finding,
    FindingGroup,
    FixPlan,
    FixResult,
    ParamSpec,
    Severity,
)
from app.services.data_health.provider_accounts import candidate_targets
from app.services.maintenance.account_merge import (
    delete_gauge_series,
    merge_gauge_series,
    plan_merge_gauge_series,
)
from app.services.source_controls_rev import reserve_source_writes

_STALE_DAYS_DEFAULT = 30
_KEY_SEP = "::"


def _key(provider_id: str, account_id: str) -> str:
    return f"{provider_id}{_KEY_SEP}{account_id}"


def _parse_key(group_key: str) -> tuple[str, str]:
    provider_id, _, account_id = group_key.partition(_KEY_SEP)
    return provider_id, account_id


def _has_config(session: Session, provider_id: str, account_id: str) -> bool:
    return (
        session.exec(
            select(ProviderConfig).where(
                col(ProviderConfig.provider_id) == provider_id,
                col(ProviderConfig.account_id) == account_id,
            )
        ).first()
        is not None
    )


def _last_event_ts(session: Session, provider_id: str, account_id: str) -> datetime | None:
    return session.execute(
        select(func.max(UsageEvent.ts)).where(
            col(UsageEvent.provider_id) == provider_id, col(UsageEvent.account_id) == account_id
        )
    ).scalar_one()


def _last_activity_ts(session: Session, provider_id: str, account_id: str) -> datetime | None:
    """Latest event or gauge write; recent card pushes also prove the
    account is live when the sidecar does not emit usage events."""
    activity_rows = union_all(
        select(func.max(UsageEvent.ts).label("activity_ts")).where(
            col(UsageEvent.provider_id) == provider_id,
            col(UsageEvent.account_id) == account_id,
        ),
        select(func.max(LatestUsage.updated_at).label("activity_ts")).where(
            col(LatestUsage.provider_id) == provider_id,
            col(LatestUsage.account_id) == account_id,
        ),
        select(func.max(QuotaSnapshot.ts).label("activity_ts")).where(
            col(QuotaSnapshot.provider_id) == provider_id,
            col(QuotaSnapshot.account_id) == account_id,
        ),
    ).subquery()
    return session.execute(select(func.max(activity_rows.c.activity_ts))).scalar_one()


def _count_latest(session: Session, provider_id: str, account_id: str) -> int:
    return session.execute(
        select(func.count())
        .select_from(LatestUsage)
        .where(
            col(LatestUsage.provider_id) == provider_id, col(LatestUsage.account_id) == account_id
        )
    ).scalar_one()


def _count_snapshots(session: Session, provider_id: str, account_id: str) -> int:
    return session.execute(
        select(func.count())
        .select_from(QuotaSnapshot)
        .where(
            col(QuotaSnapshot.provider_id) == provider_id,
            col(QuotaSnapshot.account_id) == account_id,
        )
    ).scalar_one()


def _assert_orphan(session: Session, provider_id: str, account_id: str) -> None:
    cutoff = datetime.now(UTC) - timedelta(days=_STALE_DAYS_DEFAULT)
    if _has_config(session, provider_id, account_id):
        raise ValueError(f"{provider_id}/{account_id} now has a provider config")
    last_ts = _last_activity_ts(session, provider_id, account_id)
    if last_ts and last_ts.tzinfo is None:
        last_ts = last_ts.replace(tzinfo=UTC)
    if last_ts is not None and last_ts >= cutoff:
        raise ValueError(
            f"{provider_id}/{account_id} has recent activity and is no longer orphaned"
        )
    if (
        _count_latest(session, provider_id, account_id)
        + _count_snapshots(session, provider_id, account_id)
        == 0
    ):
        raise ValueError(f"{provider_id}/{account_id} no longer has gauge data")


class OrphanGaugeSeriesCheck(Check):
    id = "orphan_gauge_series"
    title = "Quota history belongs to an inactive account"
    description = "Dashboard quota data refers to an account with no configuration or activity for at least 30 days."
    impact = (
        "Old quota cards and history can remain attached to an account that is no longer in use."
    )
    recommended_action = "Merge the quota data into another configured account or delete the stale series. Recent activity prevents cleanup."
    severity = Severity.WARN

    def detect(self, session: Session, *, stale_days: int = _STALE_DAYS_DEFAULT) -> CheckReport:
        cutoff = datetime.now(UTC) - timedelta(days=stale_days)
        safe_fix_cutoff = datetime.now(UTC) - timedelta(days=_STALE_DAYS_DEFAULT)

        # Grouped counts replace the per-pair _count_latest/_count_snapshots
        # queries; the union of their keys replaces _pairs_with_gauge_series.
        latest_counts: dict[tuple[str, str], int] = {
            (row[0], row[1]): row[2]
            for row in session.execute(
                select(  # type: ignore[call-overload]
                    LatestUsage.provider_id, LatestUsage.account_id, func.count()
                ).group_by(LatestUsage.provider_id, LatestUsage.account_id)
            )
        }
        snap_counts: dict[tuple[str, str], int] = {
            (row[0], row[1]): row[2]
            for row in session.execute(
                select(  # type: ignore[call-overload]
                    QuotaSnapshot.provider_id, QuotaSnapshot.account_id, func.count()
                ).group_by(QuotaSnapshot.provider_id, QuotaSnapshot.account_id)
            )
        }
        pairs = set(latest_counts) | set(snap_counts)

        # One query for every configured (provider, account) pair — no
        # `archived` filter, matching _has_config's semantics exactly.
        configured_pairs: set[tuple[str, str]] = {
            (row[0], row[1])
            for row in session.execute(
                select(ProviderConfig.provider_id, ProviderConfig.account_id)
            )
        }

        # One grouped max(ts) query — no `kind` filter, matching
        # _last_event_ts today (error events count as activity there too).
        last_ts_by_pair: dict[tuple[str, str], datetime] = {
            (row[0], row[1]): row[2]
            for row in session.execute(
                select(
                    UsageEvent.provider_id, UsageEvent.account_id, func.max(UsageEvent.ts)
                ).group_by(UsageEvent.provider_id, UsageEvent.account_id)
            )
        }

        # Recent sidecar card writes are activity even when they have not
        # produced UsageEvents. Keep these grouped to avoid per-account scans.
        latest_ts_by_pair = {
            (row[0], row[1]): row[2]
            for row in session.execute(
                select(
                    LatestUsage.provider_id,
                    LatestUsage.account_id,
                    func.max(LatestUsage.updated_at),
                ).group_by(LatestUsage.provider_id, LatestUsage.account_id)
            )
        }
        snapshot_ts_by_pair = {
            (row[0], row[1]): row[2]
            for row in session.execute(
                select(
                    QuotaSnapshot.provider_id,
                    QuotaSnapshot.account_id,
                    func.max(QuotaSnapshot.ts),
                ).group_by(QuotaSnapshot.provider_id, QuotaSnapshot.account_id)
            )
        }

        # candidate_targets only varies per provider_id, not per pair —
        # memoize it locally instead of re-querying for every orphan.
        candidates_by_provider: dict[str, list[str]] = {}

        groups: list[FindingGroup] = []
        for provider_id, account_id in sorted(pairs):
            if (provider_id, account_id) in configured_pairs:
                continue
            last_ts = last_ts_by_pair.get((provider_id, account_id))
            activity_candidates = [
                ts
                for ts in (
                    last_ts,
                    latest_ts_by_pair.get((provider_id, account_id)),
                    snapshot_ts_by_pair.get((provider_id, account_id)),
                )
                if ts is not None
            ]
            activity_ts = max(
                (ts.replace(tzinfo=UTC) if ts.tzinfo is None else ts for ts in activity_candidates),
                default=None,
            )
            if activity_ts is not None and activity_ts >= cutoff:
                continue  # recent events or sidecar writes mean this account is live
            safe_to_fix = activity_ts is None or activity_ts < safe_fix_cutoff
            if provider_id not in candidates_by_provider:
                candidates_by_provider[provider_id] = candidate_targets(session, provider_id)
            candidates = [a for a in candidates_by_provider[provider_id] if a != account_id]
            latest_count = latest_counts.get((provider_id, account_id), 0)
            snap_count = snap_counts.get((provider_id, account_id), 0)
            groups.append(
                FindingGroup(
                    key=_key(provider_id, account_id),
                    label=f"{provider_id}/{account_id}: orphan gauge series",
                    count=latest_count + snap_count,
                    fixable=safe_to_fix,
                    not_fixable_reason=(
                        None
                        if safe_to_fix
                        else "activity is newer than the minimum 30-day cleanup threshold"
                    ),
                    params=[
                        ParamSpec(name="action", label="Action", options=["delete", "merge"]),
                        ParamSpec(
                            name="target",
                            label="Merge target (merge only)",
                            required=False,
                            options=candidates or None,
                        ),
                    ],
                    samples=[
                        Finding(
                            label=f"{provider_id}/{account_id}",
                            detail={
                                "provider_id": provider_id,
                                "account_id": account_id,
                                "latest_usage_rows": latest_count,
                                "quota_snapshots_rows": snap_count,
                                "last_event_ts": last_ts.isoformat() if last_ts else None,
                                "last_activity_ts": activity_ts.isoformat()
                                if activity_ts
                                else None,
                            },
                        )
                    ],
                    detail={
                        "candidates": candidates,
                        "last_event_ts": last_ts.isoformat() if last_ts else None,
                        "last_activity_ts": activity_ts.isoformat() if activity_ts else None,
                    },
                )
            )
        return CheckReport(
            check_id=self.id,
            severity=self.severity,
            total_count=sum(g.count for g in groups),
            groups=groups,
        )

    def _resolve_merge_target(
        self, session: Session, provider_id: str, account_id: str, params: dict[str, Any]
    ) -> str:
        candidates = [a for a in candidate_targets(session, provider_id) if a != account_id]
        target = params.get("target")
        if not target or target not in candidates:
            raise ValueError(f"merge requires a target in {candidates}")
        return str(target)

    def plan(self, session: Session, group_key: str, params: dict[str, Any]) -> FixPlan:
        provider_id, account_id = _parse_key(group_key)
        _assert_orphan(session, provider_id, account_id)
        action = params.get("action", "delete")
        if action == "merge":
            target = self._resolve_merge_target(session, provider_id, account_id, params)
            merge_plan = plan_merge_gauge_series(
                session, provider_id=provider_id, source=account_id, target=target
            )
            return FixPlan(
                check_id=self.id,
                group_key=group_key,
                summary=f"Merge {provider_id}/{account_id} into {target}",
                counts={
                    "merged": merge_plan.merged,
                    "retagged": merge_plan.retagged,
                    "snapshots_retagged": merge_plan.snapshots_retagged,
                    "snapshots_collided": merge_plan.snapshots_collided,
                },
            )
        if action == "delete":
            return FixPlan(
                check_id=self.id,
                group_key=group_key,
                summary=f"Delete gauge series for {provider_id}/{account_id}",
                counts={
                    "latest_usage": _count_latest(session, provider_id, account_id),
                    "quota_snapshots": _count_snapshots(session, provider_id, account_id),
                },
            )
        raise ValueError(f"unknown action {action!r}; expected 'delete' or 'merge'")

    def apply(
        self, session: Session, group_key: str, params: dict[str, Any]
    ) -> tuple[FixResult, list[AsyncHook]]:
        provider_id, account_id = _parse_key(group_key)
        reserve_source_writes(session)  # before the guard reads: see merge_gauge_series
        _assert_orphan(session, provider_id, account_id)
        action = params.get("action", "delete")
        if action == "merge":
            target = self._resolve_merge_target(session, provider_id, account_id, params)
            merge_result = merge_gauge_series(
                session, provider_id=provider_id, source=account_id, target=target
            )
            return (
                FixResult(
                    check_id=self.id,
                    group_key=group_key,
                    summary=f"Merged {provider_id}/{account_id} into {target}",
                    counts={
                        "merged": merge_result.merged,
                        "retagged": merge_result.retagged,
                        "snapshots_retagged": merge_result.snapshots_retagged,
                        "snapshots_collided": merge_result.snapshots_collided,
                    },
                ),
                [],
            )
        if action == "delete":
            delete_result = delete_gauge_series(
                session, provider_id=provider_id, account_id=account_id
            )
            return (
                FixResult(
                    check_id=self.id,
                    group_key=group_key,
                    summary=f"Deleted gauge series for {provider_id}/{account_id}",
                    counts={
                        "latest_usage_deleted": delete_result.latest_usage_deleted,
                        "snapshots_deleted": delete_result.snapshots_deleted,
                    },
                ),
                [],
            )
        raise ValueError(f"unknown action {action!r}; expected 'delete' or 'merge'")
