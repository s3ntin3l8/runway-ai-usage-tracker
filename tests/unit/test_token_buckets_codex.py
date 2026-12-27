"""Codex usage from the log to the stored event: disjoint token buckets."""

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlmodel import select

from app.models.db import UsageEvent
from app.services.cost_calculator import compute_event_cost_breakdown
from app.services.event_ingestor import EventIngestor
from scripts.sidecar_pkg.event_extractors.chatgpt import parse_chatgpt_events
from tests.unit.test_event_ingestor import _seeded_session

FIXTURE = Path(__file__).parent.parent / "fixtures" / "chatgpt-sample.jsonl"


def test_codex_buckets_add_up_to_the_source_total_and_price_reasoning_once():
    records = [json.loads(line) for line in FIXTURE.read_text(encoding="utf-8").splitlines()]
    usages = [
        r["payload"]["info"]["last_token_usage"]
        for r in records
        if r["type"] == "event_msg" and r["payload"].get("type") == "token_count"
    ]
    pushes = parse_chatgpt_events([FIXTURE], "u@codex.test", datetime(2020, 1, 1, tzinfo=UTC))

    with _seeded_session() as session:
        EventIngestor(session).ingest(pushes, sidecar_id="dev-01")
        events = session.exec(select(UsageEvent).order_by(UsageEvent.ts)).all()

        assert len(events) == len(usages) == 3
        for event, usage in zip(events, usages, strict=True):
            assert (
                event.tokens_input
                + event.tokens_output
                + event.tokens_cache_read
                + event.tokens_cache_create
                + event.tokens_reasoning
            ) == usage["total_tokens"]
            # Reasoning priced once: the output cost is that of the source's
            # output count, which already includes it.
            expected = compute_event_cost_breakdown(
                session,
                provider_id=event.provider_id,
                model_id=event.model_id,
                ts=event.ts,
                tokens_input=event.tokens_input,
                tokens_output=usage["output_tokens"],
                tokens_cache_read=event.tokens_cache_read,
                tokens_cache_create=event.tokens_cache_create,
                speed=event.speed,
                service_tier=event.service_tier,
            )
            assert event.cost_output == pytest.approx(expected.output)
        assert sum(e.cost_output for e in events) > 0


def test_codex_pushes_are_flagged_as_split():
    pushes = parse_chatgpt_events([FIXTURE], "u@codex.test", datetime(2020, 1, 1, tzinfo=UTC))
    assert pushes and all(p.reasoning_split is True for p in pushes)
