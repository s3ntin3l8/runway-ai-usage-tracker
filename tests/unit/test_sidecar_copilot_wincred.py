"""The GitHub Copilot CLI login in the Windows Credential Manager (#1600).

The collector tests stub the credential store (the listing and the raw blob), so the
decoding, the rule and the origins are the real ones on every platform. The listing
itself runs against a fake ``advapi32`` to check what it returns and frees.
"""

from __future__ import annotations

import ctypes
import json
import logging
from typing import Any
from unittest.mock import patch

from app.services.account_identity import credential_fingerprint, is_entry_keyed_origin
from app.services.credential_sources import describe_origin, describe_origin_full
from app.services.credentials.sources import login_hint
from scripts import sidecar
from scripts.sidecar_pkg import wincred
from scripts.sidecar_pkg.identity import is_entry_keyed_origin as sidecar_entry_keyed
from scripts.sidecar_pkg.source_catalog import control_catalog, windows_source_for_origin

PREFIX = "https://github.com:"
SUFFIX = ".copilot-cli"
ALICE = f"{PREFIX}alice-login{SUFFIX}"
BOB = f"{PREFIX}bob-login{SUFFIX}"
FOREIGN = f"{PREFIX}carol-login.some-other-app"
ALICE_TOKEN = "gho_fake_alice"  # pragma: allowlist secret
BOB_TOKEN = "gho_fake_bob"  # pragma: allowlist secret


def _blob(token: str) -> bytes:
    """The recorded format: a bare token, UTF-16LE without a BOM."""
    return token.encode("utf-16-le")


def _origin(target: str) -> str:
    return f"keychain:copilot-cli#{credential_fingerprint(target)}"


def _rules() -> list[dict[str, Any]]:
    rules = sidecar.__REGISTRY__["providers"]["github"]["rules"]
    return [r for r in rules if "target_prefix" in r]


def _collect(
    store: dict[str, bytes],
    *,
    rules: list[dict[str, Any]] | None = None,
    system: str = "Windows",
    reads: list[str] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    def read(target: str) -> bytes | None:
        if reads is not None:
            reads.append(target)
        return store.get(target)

    with (
        patch.object(sidecar.platform, "system", return_value=system),
        # Like the real filter, the stub matches the prefix only.
        patch.object(
            wincred,
            "list_generic_targets",
            side_effect=lambda prefix: [t for t in store if t.startswith(prefix)],
        ),
        patch.object(wincred, "read_credential_bytes", side_effect=read),
    ):
        cards, blocked = sidecar.GenericCollector.collect_provider(
            "github", {"name": "GitHub Copilot", "rules": rules or _rules()}
        )
    return [c["metadata"] for c in cards], blocked


def test_the_rule_names_a_prefix_and_suffix():
    (rule,) = _rules()
    assert (rule["target_prefix"], rule["target_suffix"]) == (PREFIX, SUFFIX)
    assert "target" not in rule


def test_one_entry_is_one_credential_with_the_token_only():
    cards, _ = _collect({ALICE: _blob(ALICE_TOKEN)})

    (card,) = cards
    assert card["api_key"] == ALICE_TOKEN
    assert card["credential_origin"] == _origin(ALICE)
    assert card["identity_pending"] is True
    assert "account_id" not in card


def test_two_accounts_have_their_own_origins_and_a_renewed_token_keeps_its_own():
    before, _ = _collect({ALICE: _blob(ALICE_TOKEN), BOB: _blob(BOB_TOKEN)})
    after, _ = _collect({ALICE: _blob("gho_renewed"), BOB: _blob(BOB_TOKEN)})

    assert [c["credential_origin"] for c in before] == [_origin(ALICE), _origin(BOB)]
    assert [c["credential_origin"] for c in after] == [_origin(ALICE), _origin(BOB)]


def test_no_entry_or_another_platform_yields_nothing():
    assert _collect({}) == ([], [])
    assert _collect({ALICE: _blob(ALICE_TOKEN)}, system="Linux") == ([], [])


def test_an_entry_that_does_not_decode_or_is_empty_is_skipped():
    cards, _ = _collect({ALICE: b"\xff\xfe" + b"a", f"{PREFIX}d{SUFFIX}": b"", BOB: _blob("t")})

    assert [c["credential_origin"] for c in cards] == [_origin(BOB)]


def test_only_targets_with_both_prefix_and_suffix_are_read():
    store = {FOREIGN: _blob("foreign"), f"{PREFIX}{SUFFIX}": _blob("no-login")}

    reads: list[str] = []

    assert _collect(store, reads=reads) == ([], [])
    assert FOREIGN not in reads
    assert f"{PREFIX}{SUFFIX}" not in reads


def test_a_prefix_rule_without_a_suffix_is_skipped():
    (rule,) = _rules()
    partial = {k: v for k, v in rule.items() if k != "target_suffix"}

    assert _collect({ALICE: _blob(ALICE_TOKEN)}, rules=[partial]) == ([], [])


def test_a_token_already_found_in_config_json_is_not_sent_twice(tmp_path, monkeypatch):
    config = tmp_path / "config.json"
    config.write_text(json.dumps({"authTokens": {f"{PREFIX}alice-login": {"token": ALICE_TOKEN}}}))
    monkeypatch.setattr(sidecar, "expand_file_rule_paths", lambda _paths: [config])
    rules = sidecar.__REGISTRY__["providers"]["github"]["rules"]
    file_rule = next(r for r in rules if r["type"] == "file" and r.get("format") == "jsonc")

    cards, _ = _collect(
        {ALICE: _blob(ALICE_TOKEN), BOB: _blob(BOB_TOKEN)}, rules=[file_rule, *_rules()]
    )

    assert [(c["api_key"], c["credential_origin"]) for c in cards] == [
        (ALICE_TOKEN, f"path:{config.resolve()}"),
        (BOB_TOKEN, _origin(BOB)),
    ]


def test_neither_login_nor_token_reaches_an_origin_or_a_debug_line(caplog):
    with caplog.at_level(logging.DEBUG):
        cards, blocked = _collect(
            {ALICE: _blob(ALICE_TOKEN), f"{PREFIX}bob-login{SUFFIX}": b"\xff\xfea"}
        )

    origins = [c["credential_origin"] for c in cards] + [b["credential_origin"] for b in blocked]
    assert origins
    for text in (" ".join(origins), json.dumps(blocked), caplog.text):
        for secret in ("alice-login", "bob-login", ALICE_TOKEN):
            assert secret not in text


def test_the_server_names_the_origin_and_controls_it():
    origin = _origin(ALICE)
    name = "Copilot CLI, Windows Credential Manager"

    display = describe_origin_full(origin)
    assert (display.kind, display.label, display.app, display.detail) == (
        "keychain",
        name,
        "Copilot CLI",
        None,
    )
    assert describe_origin(origin) == ("keychain", name)
    assert login_hint(display.app) == "run `copilot login`"

    source_id = windows_source_for_origin("github", origin)
    assert source_id == "github.copilot-windows-credential"
    assert control_catalog()[source_id].platforms == ("win32",)
    assert windows_source_for_origin("github", "keychain:git:https://github.com") == (
        "github.windows-credential"
    )
    # A sibling's or the plain origin's tag must never apply to another account.
    assert is_entry_keyed_origin("github", origin)
    assert sidecar_entry_keyed("github", origin)


class _Advapi:
    """``CredEnumerateW`` over a fixed list of ``(type, target)``, recording frees."""

    def __init__(self, entries: list[tuple[int, str]], found: int = 1):
        self.records = [wincred._CredentialW(Type=kind, TargetName=name) for kind, name in entries]
        self.array = (ctypes.POINTER(wincred._CredentialW) * len(entries))(
            *[ctypes.pointer(record) for record in self.records]
        )
        self.freed: list[Any] = []
        self.filters: list[str] = []

        def enumerate_(flt, _flags, count, creds):
            self.filters.append(flt)
            if not found:
                return 0
            count._obj.value = len(entries)
            # Point the caller's ``PCREDENTIALW *`` at our array.
            out = ctypes.cast(creds, ctypes.POINTER(ctypes.c_void_p))
            out[0] = ctypes.addressof(self.array)
            return 1

        def free(pointer):
            self.freed.append(pointer)

        self.CredEnumerateW = enumerate_
        self.CredFree = free


def _list(advapi: _Advapi) -> list[str]:
    with (
        patch.object(wincred.platform, "system", return_value="Windows"),
        patch.object(wincred.ctypes, "WinDLL", create=True, return_value=advapi),
    ):
        return wincred.list_generic_targets(PREFIX)


def test_the_listing_returns_generic_targets_and_frees_the_block_once():
    advapi = _Advapi([(1, ALICE), (2, "a-domain-password"), (1, BOB)])

    assert _list(advapi) == [ALICE, BOB]
    assert advapi.filters == [f"{PREFIX}*"]
    assert len(advapi.freed) == 1


def test_a_failed_listing_is_empty_and_has_nothing_to_free():
    advapi = _Advapi([(1, ALICE)], found=0)

    assert _list(advapi) == []
    assert advapi.freed == []


def test_an_unavailable_store_is_empty():
    with (
        patch.object(wincred.platform, "system", return_value="Windows"),
        patch.object(wincred.ctypes, "WinDLL", create=True, side_effect=OSError("no dll")),
    ):
        assert wincred.list_generic_targets(PREFIX) == []
    with patch.object(wincred.platform, "system", return_value="Linux"):
        assert wincred.list_generic_targets(PREFIX) == []
