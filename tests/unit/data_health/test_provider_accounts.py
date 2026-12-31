"""Tests for app/services/data_health/provider_accounts.py."""

from __future__ import annotations

from app.services.data_health.provider_accounts import (
    make_provider_account_key,
    parse_provider_account_key,
)


def test_key_roundtrips_provider_and_account():
    key = make_provider_account_key("github", "alice@example.com")

    assert key == "github::alice@example.com"
    assert parse_provider_account_key(key) == ("github", "alice@example.com")


def test_parse_key_preserves_separators_inside_account_id():
    key = make_provider_account_key("minimax", "team::alice")

    assert parse_provider_account_key(key) == ("minimax", "team::alice")
