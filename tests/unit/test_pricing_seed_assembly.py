"""The per-provider seed rows reassemble into the original order."""

import pytest

from app.services import pricing_seed
from app.services.pricing_seed import _RUNS, PRICING_SEED, _assemble_pricing_seed
from app.services.pricing_seed_rows import (
    anthropic,
    antigravity,
    chatgpt,
    deepseek,
    gemini,
    kimi_coding,
    minimax,
    ollama,
    opencode,
    xai,
)

_MODULES = {
    "anthropic": anthropic,
    "chatgpt": chatgpt,
    "gemini": gemini,
    "antigravity": antigravity,
    "minimax": minimax,
    "kimi_coding": kimi_coding,
    "xai": xai,
    "deepseek": deepseek,
    "opencode": opencode,
    "ollama": ollama,
}


def test_assembled_seed_is_the_provider_rows_in_run_order():
    expected: list[dict] = []
    cursor = dict.fromkeys(_MODULES, 0)
    for provider, count in _RUNS:
        start = cursor[provider]
        expected.extend(_MODULES[provider].ROWS[start : start + count])
        cursor[provider] = start + count
    assert PRICING_SEED == expected
    assert all(cursor[name] == len(module.ROWS) for name, module in _MODULES.items())
    assert [row["provider_id"] for row in PRICING_SEED] == [
        provider for provider, count in _RUNS for _ in range(count)
    ]


def test_a_run_past_the_end_of_a_provider_raises(monkeypatch):
    monkeypatch.setattr(pricing_seed, "_RUNS", (*_RUNS, ("chatgpt", 1)))
    with pytest.raises(RuntimeError, match="short run for chatgpt"):
        _assemble_pricing_seed()


def test_a_provider_left_out_of_the_runs_raises(monkeypatch):
    monkeypatch.setattr(pricing_seed, "_RUNS", tuple(run for run in _RUNS if run[0] != "ollama"))
    with pytest.raises(RuntimeError, match="rows left over"):
        _assemble_pricing_seed()
