"""Unit tests for app/models/builder.py (LimitCardBuilder)."""

import pytest

from app.models.builder import LimitCardBuilder


class TestLimitCardBuilderInit:
    def test_raises_for_empty_service_name(self):
        with pytest.raises(ValueError, match="service_name"):
            LimitCardBuilder("", "🟠", "80%", "tokens")

    def test_raises_for_empty_icon(self):
        with pytest.raises(ValueError, match="icon"):
            LimitCardBuilder("Claude Pro", "", "80%", "tokens")

    def test_raises_for_none_remaining(self):
        with pytest.raises((ValueError, TypeError)):
            LimitCardBuilder("Claude Pro", "🟠", None, "tokens")

    def test_raises_for_none_unit(self):
        with pytest.raises((ValueError, TypeError)):
            LimitCardBuilder("Claude Pro", "🟠", "80%", None)


class TestLimitCardBuilderBuild:
    def test_build_returns_dict_with_mandatory_fields(self):
        card = LimitCardBuilder("Claude Pro", "🟠", "80%", "tokens").build()
        assert isinstance(card, dict)
        for field in ("service_name", "icon", "remaining", "unit", "reset", "pace", "health"):
            assert field in card, f"Missing mandatory field: {field}"

    def test_build_default_values(self):
        card = LimitCardBuilder("Claude Pro", "🟠", "80%", "tokens").build()
        assert card["reset"] == "—"
        assert card["pace"] == "Stable"
        assert card["health"] == "unknown"


class TestLimitCardBuilderSetProvider:
    def test_set_provider_sets_provider_id_and_window_type(self):
        card = (
            LimitCardBuilder("Claude Pro", "🟠", "80%", "tokens")
            .set_provider("anthropic", window_type="rolling")
            .build()
        )
        assert card["provider_id"] == "anthropic"
        assert card["window_type"] == "rolling"

    def test_set_provider_default_window_type(self):
        card = (
            LimitCardBuilder("Claude Pro", "🟠", "80%", "tokens").set_provider("anthropic").build()
        )
        assert card["provider_id"] == "anthropic"
        assert card["window_type"] == "unknown"


class TestLimitCardBuilderSetHealth:
    def test_set_health_overrides_default(self):
        card = LimitCardBuilder("Claude Pro", "🟠", "80%", "tokens").set_health("good").build()
        assert card["health"] == "good"

    def test_set_health_critical(self):
        card = LimitCardBuilder("Claude Pro", "🟠", "80%", "tokens").set_health("critical").build()
        assert card["health"] == "critical"


class TestLimitCardBuilderSetTiming:
    def test_set_timing_without_reset_at(self):
        card = (
            LimitCardBuilder("Claude Pro", "🟠", "80%", "tokens")
            .set_timing(reset="in 2h 30m")
            .build()
        )
        assert card["reset"] == "in 2h 30m"
        assert card.get("reset_at") is None

    def test_set_timing_with_reset_at(self):
        card = (
            LimitCardBuilder("Claude Pro", "🟠", "80%", "tokens")
            .set_timing(reset="in 2h 30m", reset_at="2026-04-13T12:00:00Z")
            .build()
        )
        assert card["reset"] == "in 2h 30m"
        assert card["reset_at"] == "2026-04-13T12:00:00Z"


class TestLimitCardBuilderSetPace:
    def test_set_pace_overrides_default(self):
        card = (
            LimitCardBuilder("Claude Pro", "🟠", "80%", "tokens").set_pace("Moderate Burn").build()
        )
        assert card["pace"] == "Moderate Burn"


class TestLimitCardBuilderSetDetail:
    def test_set_detail_sets_detail(self):
        card = (
            LimitCardBuilder("Claude Pro", "🟠", "80%", "tokens")
            .set_detail("20% used [OAuth]")
            .build()
        )
        assert card["detail"] == "20% used [OAuth]"


class TestLimitCardBuilderSetErrorType:
    def test_set_error_type_sets_error_type(self):
        card = (
            LimitCardBuilder("Claude Pro", "🟠", "ERR", "tokens")
            .set_error_type("auth_failed")
            .build()
        )
        assert card["error_type"] == "auth_failed"


class TestLimitCardBuilderErrorClassMethod:
    def test_error_returns_dict_with_critical_health(self):
        card = LimitCardBuilder.error("Claude Pro", "🟠", "Auth failed", "auth_failed")
        assert isinstance(card, dict)
        assert card["health"] == "critical"

    def test_error_returns_remaining_err(self):
        card = LimitCardBuilder.error("Claude Pro", "🟠", "Auth failed", "auth_failed")
        assert card["remaining"] == "ERR"

    def test_error_sets_error_type(self):
        card = LimitCardBuilder.error("Claude Pro", "🟠", "Auth failed", "auth_failed")
        assert card["error_type"] == "auth_failed"

    def test_error_with_provider_id_sets_provider_id(self):
        card = LimitCardBuilder.error(
            "Claude Pro", "🟠", "Auth failed", "auth_failed", provider_id="anthropic"
        )
        assert card["provider_id"] == "anthropic"

    def test_error_without_provider_id_has_no_provider_id(self):
        card = LimitCardBuilder.error("Claude Pro", "🟠", "Auth failed", "auth_failed")
        # provider_id should be None (not set via set_provider)
        assert card.get("provider_id") is None

    def test_error_default_error_type(self):
        card = LimitCardBuilder.error("Claude Pro", "🟠", "Something went wrong")
        assert card["error_type"] == "unknown"


class TestLimitCardBuilderFluentChaining:
    def test_all_setters_return_self(self):
        builder = LimitCardBuilder("Claude Pro", "🟠", "80%", "tokens")
        assert isinstance(builder.set_provider("anthropic"), LimitCardBuilder)
        assert isinstance(builder.set_health("good"), LimitCardBuilder)
        assert isinstance(builder.set_timing("in 1h"), LimitCardBuilder)
        assert isinstance(builder.set_pace("Stable"), LimitCardBuilder)
        assert isinstance(builder.set_detail("some detail"), LimitCardBuilder)
        assert isinstance(builder.set_error_type("auth_failed"), LimitCardBuilder)
        assert isinstance(builder.set_source("api"), LimitCardBuilder)

    def test_fluent_chain_builds_correctly(self):
        card = (
            LimitCardBuilder("Claude Pro", "🟠", "80%", "tokens")
            .set_provider("anthropic", window_type="rolling")
            .set_health("good")
            .set_timing("in 2h", reset_at="2026-04-13T14:00:00Z")
            .set_pace("Moderate Burn")
            .set_detail("80% remaining")
            .build()
        )
        assert card["service_name"] == "Claude Pro"
        assert card["provider_id"] == "anthropic"
        assert card["health"] == "good"
        assert card["pace"] == "Moderate Burn"
