"""The reason ``github_withhold_reason`` gives for each verdict of the login check."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.services import collector_github_identity as identity
from app.services.collector_failover import CollectorFailover

_CANDIDATE = {
    "source": "sidecar",
    "source_id": "src-1",
    "credential_origin": "path:/home/u/apps.json",
    "sidecar_id": "sc-1",
}


@pytest.mark.parametrize(
    ("verdict", "reason"),
    [
        (identity.UNPROVEN, "the GitHub login behind the token could not be checked"),
        (identity.STALE, "the token is still filed under its previous account"),
        (identity.SWITCHED, "the token belongs to another GitHub login"),
    ],
)
async def test_each_withholding_verdict_has_its_own_reason(
    monkeypatch: pytest.MonkeyPatch, verdict: str, reason: str
) -> None:
    monkeypatch.setattr(identity, "_check", lambda *_args: verdict)
    manager = SimpleNamespace(
        _cookie_switched_account=AsyncMock(return_value=False),
        reconcile_token_cache_from_durable_tags=AsyncMock(),
    )
    collector = SimpleNamespace(verified_subject="octocat")

    got = await CollectorFailover._switched_account(
        manager, "github", "octocat", dict(_CANDIDATE), collector
    )

    assert got == reason
    manager.reconcile_token_cache_from_durable_tags.assert_awaited_once_with(
        provider_id="github", source_id="src-1"
    )


async def test_publish_gives_no_reason_and_reconciles_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(identity, "_check", lambda *_args: identity.PUBLISH)
    manager = SimpleNamespace(reconcile_token_cache_from_durable_tags=AsyncMock())

    got = await identity.github_withhold_reason(
        manager, "github", "octocat", dict(_CANDIDATE), SimpleNamespace(verified_subject="o")
    )

    assert got is None
    manager.reconcile_token_cache_from_durable_tags.assert_not_awaited()
