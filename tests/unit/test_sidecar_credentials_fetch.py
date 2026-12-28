"""Unit tests for sidecar credentials fetchers (fetch_identity_hints and token parsing).

Covers:
- ``fetch_identity_hints`` single round-trip returning both identity + tag-hint views,
  outage tolerance, disabled rows filtering, and tag hints parsing.
- ``_parse_credential_tokens`` token parsing and disabled row filtering.
"""

from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

from tests.unit._sidecar_credentials_helpers import (  # noqa: F401
    approved_keychain_readers,
    isolate_host_credentials,
)


class TestFetchIdentityHints:
    """``fetch_identity_hints`` returns both decoupled views from a single
    ``/fleet/config`` round-trip (PR #290 round-2 review): the
    per-account identity hints for the #272 attribution fix AND the
    operator-resolved tag-hint map for the silent-listener block guard.

    The function returns ``None`` on fetch failures (outage) to
    distinguish that from a successful empty response. When the
    payload omits the ``account_tag_hints`` field (older server
    versions pre-PR #288), the tuple's tag-hint slot is ``None`` so
    the caller can preserve its prior hint map instead of clobbering
    it with an empty dict (PR #290 round-2 review).
    """

    def test_returns_none_when_urlopen_raises(self):
        from scripts.sidecar_pkg.credentials import fetch_identity_hints

        with patch("scripts.sidecar_pkg.tls.build_context", return_value=None):
            with patch("scripts.sidecar_pkg.transport.urlopen", side_effect=TimeoutError("nope")):
                result = fetch_identity_hints("https://api.example.com")
                assert result is None

    def test_returns_none_on_non_200(self):
        from scripts.sidecar_pkg.credentials import fetch_identity_hints

        with patch("scripts.sidecar_pkg.tls.build_context", return_value=None):
            with patch("scripts.sidecar_pkg.transport.urlopen") as mock_urlopen:
                ctx = MagicMock()
                ctx.__enter__ = MagicMock(
                    return_value=MagicMock(getcode=MagicMock(return_value=500))
                )
                ctx.__exit__ = MagicMock(return_value=False)
                mock_urlopen.return_value = ctx
                result = fetch_identity_hints("https://api.example.com")
                assert result is None

    def test_parses_per_account_ids_independent_of_token(self):
        from scripts.sidecar_pkg.credentials import fetch_identity_hints

        payload = json.dumps(
            {
                "config": {
                    "providers": {
                        "anthropic": {
                            "accounts": [
                                {
                                    "account_id": "default",
                                    "credential_token": "tok-default",
                                    "enabled": True,
                                },
                                {
                                    "account_id": "alice@example.com",
                                    "credential_token": "tok-alice",
                                    "enabled": True,
                                },
                                # Token-less row — must STILL appear in the
                                # identity hints.
                                {"account_id": "bob@example.com", "enabled": True},
                            ]
                        },
                        "chatgpt": {
                            "accounts": [
                                {
                                    "account_id": "default",
                                    "credential_token": "tok-chatgpt",
                                    "enabled": True,
                                }
                            ]
                        },
                        "empty": {"accounts": []},
                    }
                }
            }
        ).encode()
        with patch("scripts.sidecar_pkg.tls.build_context", return_value=None):
            with patch("scripts.sidecar_pkg.transport.urlopen") as mock_urlopen:
                ctx = MagicMock()
                ctx.__enter__ = MagicMock(
                    return_value=MagicMock(
                        getcode=MagicMock(return_value=200), read=MagicMock(return_value=payload)
                    )
                )
                ctx.__exit__ = MagicMock(return_value=False)
                mock_urlopen.return_value = ctx
                result = fetch_identity_hints("https://api.example.com")

        # Tag hints absent in payload → ``None`` slot (PR #290 round-2).
        assert result == (
            {
                "anthropic": ["default", "alice@example.com", "bob@example.com"],
                "chatgpt": ["default"],
            },
            None,
        )
        # Provider with no accounts is absent.
        assert "empty" not in result[0]

    def test_skips_disabled_rows(self):
        """Disabled rows (the per-account enable toggle) must NOT appear in
        the identity hints, regardless of credential presence (PR #283
        round-3 review)."""
        from scripts.sidecar_pkg.credentials import fetch_identity_hints

        payload = json.dumps(
            {
                "config": {
                    "providers": {
                        "anthropic": {
                            "accounts": [
                                {
                                    "account_id": "default",
                                    "credential_token": "tok-default",
                                    "enabled": True,
                                },
                                {
                                    "account_id": "alice@example.com",
                                    "credential_token": "tok-alice",
                                    "enabled": False,
                                },
                            ]
                        }
                    }
                }
            }
        ).encode()
        with patch("scripts.sidecar_pkg.tls.build_context", return_value=None):
            with patch("scripts.sidecar_pkg.transport.urlopen") as mock_urlopen:
                ctx = MagicMock()
                ctx.__enter__ = MagicMock(
                    return_value=MagicMock(
                        getcode=MagicMock(return_value=200), read=MagicMock(return_value=payload)
                    )
                )
                ctx.__exit__ = MagicMock(return_value=False)
                mock_urlopen.return_value = ctx
                result = fetch_identity_hints("https://api.example.com")

        # Disabled row is filtered out.
        assert result == ({"anthropic": ["default"]}, None)

    def test_parses_tag_hints_when_payload_carries_them(self):
        """PR #288 / #290: the operator-resolved tag-hint map comes back
        in the same payload as ``account_tag_hints``. The fetcher
        returns it as the second tuple slot."""
        from scripts.sidecar_pkg.credentials import fetch_identity_hints

        payload = json.dumps(
            {
                "config": {"providers": {}},
                "account_tag_hints": {
                    "anthropic": {
                        "path:/home/alice/.claude/.credentials.json": "alice@example.com",
                    },
                    "chatgpt": {
                        "path:/home/alice/.codex/auth.json": "alice@example.com",
                        # Defensive: non-string entries are dropped.
                        "broken_entry": 42,
                    },
                },
            }
        ).encode()
        with patch("scripts.sidecar_pkg.tls.build_context", return_value=None):
            with patch("scripts.sidecar_pkg.transport.urlopen") as mock_urlopen:
                ctx = MagicMock()
                ctx.__enter__ = MagicMock(
                    return_value=MagicMock(
                        getcode=MagicMock(return_value=200), read=MagicMock(return_value=payload)
                    )
                )
                ctx.__exit__ = MagicMock(return_value=False)
                mock_urlopen.return_value = ctx
                result = fetch_identity_hints("https://api.example.com")

        assert result == (
            {},
            {
                "anthropic": {"path:/home/alice/.claude/.credentials.json": "alice@example.com"},
                "chatgpt": {"path:/home/alice/.codex/auth.json": "alice@example.com"},
            },
        )

    def test_single_round_trip_parses_both_views(self):
        """``fetch_identity_hints`` issues exactly one HTTP GET and parses
        both views from the same payload (PR #290 round-2 review —
        earlier code split this across two fetchers, doubling the
        request load on every heartbeat)."""
        from scripts.sidecar_pkg.credentials import fetch_identity_hints

        payload = json.dumps(
            {
                "config": {
                    "providers": {
                        "anthropic": {
                            "accounts": [{"account_id": "default", "enabled": True}],
                        }
                    }
                },
                "account_tag_hints": {
                    "anthropic": {"provider:anthropic": "default"},
                },
            }
        ).encode()

        call_count = {"n": 0}

        def _counted(*args, **kwargs):
            call_count["n"] += 1
            return MagicMock(
                __enter__=MagicMock(
                    return_value=MagicMock(
                        getcode=MagicMock(return_value=200),
                        read=MagicMock(return_value=payload),
                    )
                ),
                __exit__=MagicMock(return_value=False),
            )

        with patch("scripts.sidecar_pkg.tls.build_context", return_value=None):
            with patch("scripts.sidecar_pkg.transport.urlopen", side_effect=_counted):
                fetch_identity_hints("https://api.example.com")

        assert call_count["n"] == 1, (
            f"fetch_identity_hints should hit /fleet/config once, "
            f"not {call_count['n']} times — both views must share the response."
        )


class TestParseCredentialTokens:
    """The token map is the subset of accounts the server issued a token for."""

    def test_keeps_only_enabled_rows_that_carry_a_token(self):
        from scripts.sidecar_pkg.credentials import _parse_credential_tokens

        def row(account_id, **extra):
            return {"account_id": account_id, "enabled": True, **extra}

        payload = {
            "config": {
                "providers": {
                    "anthropic": {
                        "accounts": [
                            row("default", credential_token="tok-default"),
                            row("alice@example.com", credential_token="tok-alice"),
                            row("bob@example.com"),
                            row("carol@example.com", credential_token="tok-carol", enabled=False),
                        ]
                    },
                    "chatgpt": {"accounts": [row("default", credential_token="tok-chatgpt")]},
                }
            }
        }

        assert _parse_credential_tokens(payload) == {
            ("anthropic", "default"): "tok-default",
            ("anthropic", "alice@example.com"): "tok-alice",
            ("chatgpt", "default"): "tok-chatgpt",
        }
