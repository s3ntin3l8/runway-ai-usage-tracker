"""Tests for app/services/data_health/checks/unpriced_tier_events.py."""

from __future__ import annotations

from datetime import UTC, datetime

from app.services.data_health.checks.unpriced_tier_events import UnpricedTierEventsCheck
from app.services.pricing_seed import seed_pricing_table
from tests.unit.data_health.conftest import make_event

_TS = datetime(2026, 12, 15, tzinfo=UTC)


def _event(session, event_id, provider, model, **kw):
    return make_event(
        session,
        event_id=event_id,
        provider_id=provider,
        model_id=model,
        ts=kw.pop("ts", _TS),
        **kw,
    )


def _detect(session):
    seed_pricing_table(session)
    return UnpricedTierEventsCheck().detect(session)


def test_nothing_to_report_without_tiered_events(session):
    _event(session, "1", "chatgpt", "gpt-6.3-astra")
    assert _detect(session).total_count == 0


def test_a_tier_with_a_published_multiplier_is_not_reported(session):
    _event(session, "1", "chatgpt", "gpt-6.3-astra", speed="fast", service_tier="priority")
    _event(session, "2", "anthropic", "opus-5.5", speed="fast", service_tier="standard")
    _event(session, "3", "anthropic", "opus-5.5", service_tier="batch")
    assert _detect(session).total_count == 0


def test_a_tier_the_model_does_not_publish_is_reported(session):
    for i in range(3):
        _event(session, f"f{i}", "chatgpt", "gpt-5.5-pro", speed="fast", service_tier="priority")
    _event(session, "b", "chatgpt", "gpt-5.3-codex", service_tier="batch")
    report = _detect(session)
    got = {g.key: g.count for g in report.groups}
    assert got == {
        "chatgpt/gpt-5.5-pro/fast": 3,
        "chatgpt/gpt-5.3-codex/batch": 1,
    }
    assert report.total_count == 4
    assert all(not g.fixable for g in report.groups)


def test_anthropic_priority_tier_is_never_reported(session):
    _event(session, "1", "anthropic", "opus-5.5", speed="standard", service_tier="priority")
    assert _detect(session).total_count == 0


def test_a_tier_no_multiplier_can_price_is_not_reported(session):
    """Flex has no multiplier to seed, so listing it could never be cleared."""
    _event(session, "1", "chatgpt", "gpt-6.3-astra", speed="standard", service_tier="flex")
    assert _detect(session).total_count == 0


def test_an_unpriced_model_is_left_to_unpriced_models(session):
    _event(session, "1", "chatgpt", "gpt-9-nope", speed="fast", service_tier="priority")
    assert _detect(session).total_count == 0
