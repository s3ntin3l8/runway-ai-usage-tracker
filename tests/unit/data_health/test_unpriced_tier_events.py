"""Tests for app/services/data_health/checks/unpriced_tier_events.py."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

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


@pytest.mark.parametrize("speed", ["standard", None])
def test_a_tier_runway_has_no_rate_for_is_reported(session, speed):
    for i in range(2):
        _event(session, str(i), "chatgpt", "gpt-6.3-astra", speed=speed, service_tier="flex")
    report = _detect(session)
    assert report.total_count == 2
    (group,) = report.groups
    assert group.key == "chatgpt/gpt-6.3-astra/flex"
    assert group.count == 2
    assert group.samples[0].detail["tier"] == "flex"
    assert not group.fixable
    assert "bills it as standard" in group.not_fixable_reason


@pytest.mark.parametrize("service_tier", ["standard", "priority", "batch", None])
def test_known_tiers_add_no_unknown_tier_finding(session, service_tier):
    _event(session, "1", "chatgpt", "gpt-6.3-astra", service_tier=service_tier)
    assert _detect(session).total_count == 0


def test_a_fast_event_is_not_also_reported_for_its_tier(session):
    _event(session, "1", "chatgpt", "gpt-6.3-astra", speed="fast", service_tier="flex")
    assert _detect(session).total_count == 0


def test_an_unpriced_model_is_left_to_unpriced_models(session):
    _event(session, "1", "chatgpt", "gpt-9-nope", speed="fast", service_tier="priority")
    assert _detect(session).total_count == 0
