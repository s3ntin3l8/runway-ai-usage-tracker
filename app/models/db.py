"""Backward-compatibility shim: table classes live in domain modules.

Import this module, not a domain module, before ``SQLModel.metadata.create_all``.
A domain module registers only its own tables.
"""

from app.core.encryption import encryption_service
from app.models.db_claude_cloud import (
    ClaudeCloudCollectorState,
    ClaudeCloudSessionCheckpoint,
    ClaudeCloudSessionUsage,
    ClaudeCloudVerification,
    ClaudeCloudVerificationArchive,
    ClaudeRemoteSessionHint,
)
from app.models.db_credentials import (
    CredentialSource,
    CredentialTag,
    PendingCredentialTag,
    ProviderAccountLabel,
    ProviderAccountMerge,
    ProviderConfig,
)
from app.models.db_opencode_console import OpenCodeConsoleState
from app.models.db_sidecar import (
    SidecarDevice,
    SidecarPairingCode,
    SidecarRegistry,
    SidecarRequestReceipt,
    SidecarSourceCommand,
    SidecarSourceContribution,
    SidecarSourceRevision,
    SidecarSourceState,
)
from app.models.db_system import (
    ApiKey,
    AuditLog,
    ProviderPricing,
    SessionName,
    SystemConfig,
    WebhookConfig,
    WebhookCredentialAlert,
)
from app.models.db_usage import (
    LatestUsage,
    LatestUsageContribution,
    PendingUsageEvent,
    QuotaSnapshot,
    UsageEvent,
    UsagePeriodRollup,
    UsageWindow,
)
from app.models.db_xai_cloud import XaiCloudState

__all__ = [
    "ApiKey",
    "AuditLog",
    "ClaudeCloudCollectorState",
    "ClaudeCloudSessionCheckpoint",
    "ClaudeCloudSessionUsage",
    "ClaudeCloudVerification",
    "ClaudeCloudVerificationArchive",
    "ClaudeRemoteSessionHint",
    "CredentialSource",
    "CredentialTag",
    "encryption_service",
    "LatestUsage",
    "LatestUsageContribution",
    "OpenCodeConsoleState",
    "PendingCredentialTag",
    "PendingUsageEvent",
    "ProviderAccountLabel",
    "ProviderAccountMerge",
    "ProviderConfig",
    "ProviderPricing",
    "QuotaSnapshot",
    "SessionName",
    "SidecarDevice",
    "SidecarPairingCode",
    "SidecarRegistry",
    "SidecarRequestReceipt",
    "SidecarSourceCommand",
    "SidecarSourceContribution",
    "SidecarSourceRevision",
    "SidecarSourceState",
    "SystemConfig",
    "UsageEvent",
    "UsagePeriodRollup",
    "UsageWindow",
    "XaiCloudState",
    "WebhookConfig",
    "WebhookCredentialAlert",
]
