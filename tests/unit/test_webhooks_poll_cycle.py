"""A percentage-only card must alert through a real poll cycle."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlmodel import Session, SQLModel, create_engine
from sqlmodel.pool import StaticPool

from app.models.db import WebhookConfig
from app.services.collectors.kimi_coding import KimiCodingCollector
from app.services.poller import BackgroundPoller


@pytest.fixture(name="engine")
def engine_fixture():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    SQLModel.metadata.create_all(engine)
    return engine


def _kimi_cards(ratio: float) -> list[dict]:
    collector = KimiCodingCollector()
    card = collector._card_from_ratio({"used_ratio": ratio}, "weekly", "config", label="Weekly")
    return collector._tag_results([card])


@pytest.mark.asyncio
async def test_ratio_only_card_fires_once_and_rearms(engine):
    with Session(engine) as session:
        session.add(
            WebhookConfig(
                provider_id="kimi_coding",
                threshold_pct=80.0,
                url="https://discord.com/api/webhooks/123/token",
                channel="discord",
                active=True,
            )
        )
        session.commit()

    client = AsyncMock()
    client.__aenter__.return_value = client
    client.post.return_value = MagicMock()
    poller = BackgroundPoller(interval_seconds=900)

    async def poll(ratio: float) -> int:
        manager.collect_all = AsyncMock(return_value=_kimi_cards(ratio))
        await poller.poll_now()
        return client.post.await_count

    with (
        patch("app.services.poller.engine", engine),
        patch("app.services.poller.manager") as manager,
        patch("app.services.webhooks.httpx.AsyncClient", return_value=client),
        patch("app.services.credential_alerts.check_credential_alerts", new=AsyncMock()),
    ):
        manager.last_collection_outcomes = []
        assert await poll(0.97) == 1
        assert await poll(0.97) == 1  # same breach
        assert await poll(0.10) == 1  # recovered: re-arms
        assert await poll(0.97) == 2

    fields = client.post.await_args.kwargs["json"]["embeds"][0]["fields"]
    assert {"name": "Usage", "value": "97.0%", "inline": True} in fields
