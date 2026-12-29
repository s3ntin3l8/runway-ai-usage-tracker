"""Matching a per-model quota series to the event models that spend it."""

import pytest

from app.services.queries.quota_series_models import series_covers_model


@pytest.mark.parametrize(
    ("provider_id", "series", "model", "covered"),
    [
        ("anthropic", "sonnet", "sonnet", True),
        ("anthropic", "sonnet", "sonnet-4.6", True),
        ("anthropic", "sonnet", "claude-sonnet-4-5-20250929", True),
        ("anthropic", "sonnet", "claude-3-5-sonnet-20241022", True),
        ("anthropic", "sonnet", "opus-4.8", False),
        ("anthropic", "claude-fable", "fable-5.1", True),
        ("anthropic", "claude-opus-4", "opus-4", True),
        ("anthropic", "claude-opus-4", "opus-4.8", False),
        ("anthropic", "claude-opus-4", "opus", False),
        ("anthropic", "claude-opus-4.8", "claude-opus-4-8[1m]", True),
        ("anthropic", "oauth_apps", "sonnet-4.6", False),
        ("anthropic", "sonnet", "unknown", False),
        ("gemini", "flash", "flash-2.5", True),
        ("gemini", "flash", "flash-3-preview", True),
        ("gemini", "flash", "flash-lite-3.1", False),
        ("gemini", "flash-lite", "flash-lite-3.1", True),
        ("gemini", "pro", "gemini-2.5-pro", True),
        ("gemini", "pro", "gemini-4-argon", False),
        ("gemini", "gemini-4-argon", "gemini-4-argon", True),
        ("gemini", "gemini-4-argon-preview", "gemini-4-argon", True),
        ("gemini", "Gemini-4-Argon", "gemini-4-argon", True),
        ("gemini", "gemini-4-argon", "gemini-4-neon", False),
        ("gemini", "gemini-4-argon", "pro-3.1-preview", False),
        ("gemini", "flash", "Gemini-2.5-Flash", True),
        ("chatgpt", "gpt-5", "gpt-5", False),
    ],
)
def test_series_covers_model(provider_id, series, model, covered):
    assert series_covers_model(provider_id, series, model) is covered
