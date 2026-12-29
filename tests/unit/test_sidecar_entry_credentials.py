"""Several accounts in one Copilot credential file (#536)."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import pytest

from app.services.account_identity import credential_fingerprint
from scripts import sidecar

APP_A = "github.com:Iv1.b507a08c87ecfe98"
APP_B = "github.com:Iv23ctfURkiMfJ4xr5mv"
LOGIN_A = "https://github.com:alice-login"
LOGIN_B = "https://github.com:bob-login"


def _rule(fmt: str) -> dict[str, Any]:
    (rule,) = [
        r
        for r in sidecar.__REGISTRY__["providers"]["github"]["rules"]
        if r["type"] == "file" and r.get("format") == fmt
    ]
    return rule


def _collect(
    monkeypatch: pytest.MonkeyPatch,
    paths: list[Path],
    fmt: str = "json",
    hints: dict[str, str] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    monkeypatch.setattr(sidecar, "expand_file_rule_paths", lambda _paths: paths)
    cards, blocked = sidecar.GenericCollector.collect_provider(
        "github",
        {"name": "GitHub Copilot", "rules": [_rule(fmt)]},
        account_label_hints={"github": hints or {}},
    )
    return [c["metadata"] for c in cards], blocked


def _origins(cards: list[dict[str, Any]]) -> dict[str, str]:
    return {card["api_key"]: card["credential_origin"] for card in cards}


def _write(path: Path, entries: dict[str, Any]) -> Path:
    path.write_text(json.dumps(entries))
    return path


def _suffixed(path: Path, key: str) -> str:
    return f"path:{path.resolve()}#{credential_fingerprint(key)}"


def test_two_accounts_give_two_origins_hashed_from_the_entry_key(monkeypatch, tmp_path, caplog):
    path = _write(
        tmp_path / "config.json",
        {"authTokens": {LOGIN_A: {"token": "gho_a"}, LOGIN_B: {"token": "gho_b"}}},
    )

    with caplog.at_level(logging.DEBUG):
        cards, blocked = _collect(monkeypatch, [path], "jsonc")

    assert _origins(cards) == {
        "gho_a": _suffixed(path, LOGIN_A),
        "gho_b": _suffixed(path, LOGIN_B),
    }
    for text in (json.dumps([cards, blocked]), caplog.text):
        assert "alice-login" not in text
        assert "bob-login" not in text


def test_one_account_keeps_the_plain_origin_and_the_known_app_id_wins(monkeypatch, tmp_path):
    path = _write(
        tmp_path / "apps.json",
        {
            "github.com:zzz-unknown": {"oauth_token": "ghu_a"},
            APP_A: {"user": "me", "oauth_token": "ghu_a"},
        },
    )

    cards, _ = _collect(monkeypatch, [path])

    assert _origins(cards) == {"ghu_a": f"path:{path.resolve()}"}


def test_origin_follows_the_entry_across_refreshes_and_new_accounts(monkeypatch, tmp_path):
    path = tmp_path / "apps.json"
    _write(path, {APP_A: {"oauth_token": "ghu_a"}, APP_B: {"oauth_token": "ghu_b"}})
    before = _origins(_collect(monkeypatch, [path])[0])

    _write(
        path,
        {
            "github.com:aaa-sorts-first": {"oauth_token": "ghu_c"},
            APP_A: {"oauth_token": "ghu_a2"},
            APP_B: {"oauth_token": "ghu_b"},
        },
    )
    after = _origins(_collect(monkeypatch, [path])[0])

    assert after["ghu_a2"] == before["ghu_a"]
    assert after["ghu_b"] == before["ghu_b"]
    assert after["ghu_c"] == _suffixed(path, "github.com:aaa-sorts-first")


def test_one_token_under_two_entries_or_two_files_is_one_credential(monkeypatch, tmp_path):
    apps = _write(
        tmp_path / "apps.json",
        {APP_A: {"oauth_token": "ghu_a"}, APP_B: {"oauth_token": "ghu_b"}},
    )
    hosts = _write(tmp_path / "hosts.json", {"github.com": {"oauth_token": "ghu_b"}})

    cards, _ = _collect(monkeypatch, [apps, hosts])

    assert [c["api_key"] for c in cards] == ["ghu_a", "ghu_b"]


def test_a_leftover_token_of_the_same_login_is_not_a_second_account(monkeypatch, tmp_path):
    path = _write(
        tmp_path / "config.json",
        {"authTokens": {LOGIN_A: {"token": "gho_new"}}, "copilotTokens": {LOGIN_A: "gho_old"}},
    )

    cards, _ = _collect(monkeypatch, [path], "jsonc")

    assert _origins(cards) == {"gho_new": f"path:{path.resolve()}"}


def test_a_tag_on_the_plain_origin_reaches_no_suffixed_one(monkeypatch, tmp_path):
    path = _write(
        tmp_path / "apps.json",
        {APP_A: {"oauth_token": "ghu_a"}, APP_B: {"oauth_token": "ghu_b"}},
    )
    hints = {f"path:{path.resolve()}": "alice", _suffixed(path, APP_B): "bob"}

    cards, _ = _collect(monkeypatch, [path], hints=hints)

    by_token = {c["api_key"]: c for c in cards}
    assert by_token["ghu_a"]["identity_pending"] is True
    assert "account_id" not in by_token["ghu_a"]
    assert by_token["ghu_b"]["account_id"] == "bob"
