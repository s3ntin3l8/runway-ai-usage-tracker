"""PATCHing a threshold alert that already fired must arm it again (#1689)."""

from datetime import UTC, datetime
from unittest.mock import AsyncMock, patch

import pytest
from sqlmodel import Session, SQLModel, create_engine
from sqlmodel.pool import StaticPool

from app.core.db import get_session
from app.main import app
from app.models.db import ProviderConfig, WebhookConfig
from app.models.schemas import LimitCard
from app.services.webhooks import check_and_fire
from tests.fixtures.test_client import TestClient

_URL = "https://discord.com/api/webhooks/123/token"
_ACCOUNT = "work@example.com"


@pytest.fixture(name="session")
def session_fixture():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        session.add(ProviderConfig(provider_id="anthropic", account_id=_ACCOUNT))
        session.commit()
        yield session


@pytest.fixture(name="client")
def client_fixture(session):
    app.dependency_overrides[get_session] = lambda: session
    yield TestClient(app)
    app.dependency_overrides.clear()


def _cards(used_pct: float) -> list[LimitCard]:
    return [
        LimitCard(
            service_name="Claude",
            icon="C",
            remaining=f"{100 - used_pct}%",
            unit="tokens",
            reset="5h",
            health="warning",
            pace="high",
            detail="",
            provider_id="anthropic",
            account_id=_ACCOUNT,
            used_value=used_pct,
            limit_value=100.0,
            data_source="api",
        )
    ]


async def _deliveries(session: Session, used_pct: float) -> int:
    with patch("app.services.webhooks.fire_webhook", new_callable=AsyncMock) as fire:
        await check_and_fire(_cards(used_pct), session)
    return fire.await_count


def _add_webhook(session: Session, **overrides) -> int:
    config = WebhookConfig(
        provider_id="anthropic",
        threshold_pct=50.0,
        url=_URL,
        channel="discord",
        **overrides,
    )
    session.add(config)
    session.commit()
    assert config.id is not None
    return config.id


@pytest.mark.parametrize(
    "patch_body",
    [
        {"threshold_pct": 95.0},
        {"url": "https://discord.com/api/webhooks/456/token"},
        {"account_id": _ACCOUNT},
    ],
)
async def test_patch_that_changes_the_alert_rearms_it(client, session, patch_body):
    webhook_id = _add_webhook(session)
    assert await _deliveries(session, 82.0) == 1

    response = client.patch(f"/api/v1/system/webhooks/{webhook_id}", json=patch_body)

    assert response.status_code == 200
    assert await _deliveries(session, 99.0) == 1


async def test_patch_clearing_account_scope_rearms(client, session):
    webhook_id = _add_webhook(session, account_id=_ACCOUNT)
    assert await _deliveries(session, 82.0) == 1

    response = client.patch(f"/api/v1/system/webhooks/{webhook_id}", json={"account_id": None})

    assert response.status_code == 200
    assert await _deliveries(session, 99.0) == 1


async def test_switching_a_webhook_on_again_rearms_it(client, session):
    webhook_id = _add_webhook(session, active=False, last_fired_at=datetime.now(UTC))

    response = client.patch(f"/api/v1/system/webhooks/{webhook_id}", json={"active": True})

    assert response.status_code == 200
    assert await _deliveries(session, 99.0) == 1


@pytest.mark.parametrize("account_id", [None, _ACCOUNT])
async def test_patch_repeating_current_values_stays_fired(client, session, account_id):
    webhook_id = _add_webhook(session, account_id=account_id)
    assert await _deliveries(session, 82.0) == 1

    response = client.patch(
        f"/api/v1/system/webhooks/{webhook_id}",
        json={"threshold_pct": 50.0, "url": _URL, "account_id": account_id, "active": True},
    )

    assert response.status_code == 200
    assert await _deliveries(session, 99.0) == 0
