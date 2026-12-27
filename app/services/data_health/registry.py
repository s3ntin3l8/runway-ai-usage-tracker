"""The fixed list of Data Health checks, in dependency order. Ordering here
is cosmetic for iteration (a scan just runs them all); `Check.blocked_by`
is what actually enforces "fix config_default_keyed before legacy_provider_ids
findings feed unpriced_models" — see `jobs.py`, which computes each report's
`blocked_by` from the *other* checks' live findings before an apply is
allowed to run.
"""

from __future__ import annotations

from app.services.data_health.base import Check
from app.services.data_health.checks.alert_channels import AlertChannelsCheck
from app.services.data_health.checks.case_split_project_labels import (
    CaseSplitProjectLabelsCheck,
)
from app.services.data_health.checks.cloud_coarse_events import CloudCoarseEventsCheck
from app.services.data_health.checks.cloud_events_reset import CloudEventsResetCheck
from app.services.data_health.checks.cloud_session_lead_repo import (
    CloudSessionLeadRepoCheck,
)
from app.services.data_health.checks.config_default_keyed import ConfigDefaultKeyedCheck
from app.services.data_health.checks.duplicate_telemetry_events import (
    DuplicateTelemetryEventsCheck,
)
from app.services.data_health.checks.fallback_priced_events import (
    FallbackPricedEventsCheck,
)
from app.services.data_health.checks.inconsistent_project_labels import (
    InconsistentProjectLabelsCheck,
)
from app.services.data_health.checks.legacy_provider_ids import LegacyProviderIdsCheck
from app.services.data_health.checks.lone_default_events import LoneDefaultEventsCheck
from app.services.data_health.checks.minimax_background_sessions import (
    MinimaxBackgroundSessionsCheck,
)
from app.services.data_health.checks.misidentified_gauge_series import (
    MisidentifiedGaugeSeriesCheck,
)
from app.services.data_health.checks.opencode_console_overlap import OpenCodeConsoleOverlapCheck
from app.services.data_health.checks.openrouter_model_events import OpenRouterModelEventsCheck
from app.services.data_health.checks.orphan_credential_sources import OrphanCredentialSourcesCheck
from app.services.data_health.checks.orphan_credential_tags import OrphanCredentialTagsCheck
from app.services.data_health.checks.orphan_gauge_series import OrphanGaugeSeriesCheck
from app.services.data_health.checks.path_shaped_projects import PathShapedProjectsCheck
from app.services.data_health.checks.pending_events import PendingEventsCheck
from app.services.data_health.checks.reasoning_double_count import (
    ReasoningDoubleCountCheck,
)
from app.services.data_health.checks.rollup_drift import RollupDriftCheck
from app.services.data_health.checks.side_call_project_labels import (
    SideCallProjectLabelsCheck,
)
from app.services.data_health.checks.stale_credential_rules import StaleCredentialRulesCheck
from app.services.data_health.checks.stale_credential_sources import StaleCredentialSourcesCheck
from app.services.data_health.checks.stale_priced_models import StalePricedModelsCheck
from app.services.data_health.checks.superseded_default_cards import SupersededDefaultCardsCheck
from app.services.data_health.checks.unpriced_claude_accounts import (
    UnpricedClaudeAccountsCheck,
)
from app.services.data_health.checks.unpriced_models import UnpricedModelsCheck
from app.services.data_health.checks.unpriced_tier_events import UnpricedTierEventsCheck
from app.services.data_health.checks.worktree_project_labels import (
    WorktreeProjectLabelsCheck,
)

REGISTRY: list[Check] = [
    ConfigDefaultKeyedCheck(),
    LegacyProviderIdsCheck(),
    OpenRouterModelEventsCheck(),
    OpenCodeConsoleOverlapCheck(),
    SupersededDefaultCardsCheck(),
    LoneDefaultEventsCheck(),
    OrphanCredentialTagsCheck(),
    OrphanCredentialSourcesCheck(),
    StaleCredentialSourcesCheck(),
    StaleCredentialRulesCheck(),
    OrphanGaugeSeriesCheck(),
    MisidentifiedGaugeSeriesCheck(),
    ReasoningDoubleCountCheck(),
    UnpricedModelsCheck(),
    StalePricedModelsCheck(),
    FallbackPricedEventsCheck(),
    UnpricedTierEventsCheck(),
    UnpricedClaudeAccountsCheck(),
    RollupDriftCheck(),
    MinimaxBackgroundSessionsCheck(),
    PathShapedProjectsCheck(),
    InconsistentProjectLabelsCheck(),
    WorktreeProjectLabelsCheck(),
    SideCallProjectLabelsCheck(),
    CaseSplitProjectLabelsCheck(),
    CloudCoarseEventsCheck(),
    CloudEventsResetCheck(),
    CloudSessionLeadRepoCheck(),
    DuplicateTelemetryEventsCheck(),
    PendingEventsCheck(),
    AlertChannelsCheck(),
]

BY_ID: dict[str, Check] = {check.id: check for check in REGISTRY}


def get_check(check_id: str) -> Check:
    try:
        return BY_ID[check_id]
    except KeyError:
        raise KeyError(f"unknown data health check id: {check_id!r}") from None
