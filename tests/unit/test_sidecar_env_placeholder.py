"""``{{ENV:NAME}}`` registry path placeholder (the Copilot CLI's ``COPILOT_HOME``)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from tests.unit._sidecar_helpers import (
    REPO_ROOT,
    isolate_host_credentials,  # noqa: F401 — fixture
)

if str(REPO_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))
import sidecar as sc

TOKEN = "gho_" + "a" * 36
COPILOT_PATH = "{{ENV:COPILOT_HOME}}/config.json"


class TestResolvePath:
    def test_set_variable_expands(self, monkeypatch, tmp_path):
        monkeypatch.setenv("RUNWAY_TEST_X", str(tmp_path))
        assert sc.resolve_path("{{ENV:RUNWAY_TEST_X}}/a") == tmp_path / "a"

    @pytest.mark.parametrize("value", [None, "", "   "])
    def test_unset_or_empty_variable_skips_the_path(self, monkeypatch, value):
        if value is None:
            monkeypatch.delenv("RUNWAY_TEST_X", raising=False)
        else:
            monkeypatch.setenv("RUNWAY_TEST_X", value)
        assert sc.resolve_path("{{ENV:RUNWAY_TEST_X}}/a") is None
        assert sc.resolve_paths("{{ENV:RUNWAY_TEST_X}}/a") == []
        assert sc.expand_file_rule_paths(["{{ENV:RUNWAY_TEST_X}}/a"]) == []

    def test_plain_paths_are_unaffected(self):
        assert sc.resolve_path("/x/y") == Path("/x/y")


def _copilot_rule() -> dict:
    for rule in sc.__REGISTRY__["providers"]["github"]["rules"]:
        if rule.get("type") == "file" and COPILOT_PATH in rule.get("paths", []):
            return rule
    raise AssertionError("no Copilot CLI rule with the COPILOT_HOME path")


def _collect():
    config = {"name": "github", "icon": "🔑", "rules": [_copilot_rule()]}
    return sc.GenericCollector.collect_provider("github", config)


@pytest.mark.usefixtures("isolate_host_credentials")
def test_copilot_home_config_yields_a_candidate(monkeypatch, tmp_path):
    home = tmp_path / "relocated"
    home.mkdir()
    (home / "config.json").write_text(
        "// comment\n" + json.dumps({"authTokens": {"https://github.com:octo": {"token": TOKEN}}}),
        encoding="utf-8",
    )
    monkeypatch.setenv("COPILOT_HOME", str(home))
    monkeypatch.setattr(sc, "v2_db_for_auth", lambda _p: None)

    results, blocked = _collect()

    assert results, f"no candidate card (blocked: {blocked})"
    # Compare the field, not serialized JSON: JSON doubles Windows backslashes.
    origins = [card["metadata"]["credential_origin"] for card in results]
    assert f"path:{home / 'config.json'}" in origins


@pytest.mark.usefixtures("isolate_host_credentials")
def test_copilot_home_unset_yields_nothing_and_raises_nothing(monkeypatch):
    monkeypatch.delenv("COPILOT_HOME", raising=False)
    monkeypatch.setattr(sc, "v2_db_for_auth", lambda _p: None)

    results, blocked = _collect()

    assert (results, blocked) == ([], [])
