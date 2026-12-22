"""Request models for the provider-config endpoints.

Moved verbatim out of system_provider_config so the helper modules can
import them without a cycle.
"""

from typing import Literal

from pydantic import BaseModel, Field


class _CredentialSourcePreference(BaseModel):
    source_id: str
    enabled: bool
    # Zero-based ordering rank; duplicate ranks are resolved by source_id.
    priority: int = Field(ge=0)


class _CredentialSourcesUpdate(BaseModel):
    sources: list[_CredentialSourcePreference]
    all_machines: bool = False


class _ProviderConfigUpdate(BaseModel):
    enabled: bool | None = None
    archived: bool | None = None
    api_key: str | None = None  # empty string = clear, None = no change
    session_cookie: str | None = None  # empty string = clear, None = no change
    # Explicit clear flags (PR #287). Mirrors the implicit "empty string = clear"
    # contract above but lets the UI show a dedicated "Clear stored credential"
    # button without ambiguous blank-string semantics. When set to True the
    # corresponding `api_key` / `session_cookie` field is ignored and the
    # stored credential is wiped. Always wins over a same-field write.
    clear_api_key: bool | None = None
    clear_session_cookie: bool | None = None
    account_label: str | None = None
    poll_interval_seconds: int | None = None
    collection_strategies: list[dict] | None = None  # [{"id": "web", "enabled": true}, ...]
    opencode_workspace_id: str | None = None  # empty string clears; None = no change
    billing_type: Literal["subscription", "pay_as_you_go", "unknown"] | None = None
    # Claude (#1427): the organization a claude.ai session that reaches several is bound
    # to. Proven against the session it comes with, or the session the account holds.
    organization_id: str | None = None


class _AccountPreviewRequest(BaseModel):
    """Body for POST /provider-config/preview-account (#287).

    The wizard's step 2 debounces keystrokes into this endpoint, derives the
    canonical ``account_id`` from the credential, and surfaces "this
    identity already exists" via 409.
    """

    provider_id: str
    api_key: str | None = None
    session_cookie: str | None = None
    organization_id: str | None = None
    # Ask the server to prove how the account behind this credential bills.
    # Off by default: the operator asks for it explicitly ("Detect billing
    # model"), and a model nobody asked for is never offered as a choice.
    # (Which account a Claude credential belongs to is proven on every preview.)
    detect_billing: bool = False


class _ConsoleOrganizationsRequest(BaseModel):
    session_cookie: str


# Public names for the module-boundary rule. Callers that already imported the
# private names keep doing so from system_provider_config.
AccountPreviewRequest = _AccountPreviewRequest
ConsoleOrganizationsRequest = _ConsoleOrganizationsRequest
CredentialSourcePreference = _CredentialSourcePreference
CredentialSourcesUpdate = _CredentialSourcesUpdate
ProviderConfigUpdate = _ProviderConfigUpdate
