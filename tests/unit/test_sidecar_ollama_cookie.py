"""The sidecar finds an Ollama session under any of the cookie names the registry lists."""

from __future__ import annotations

from tests.unit._sidecar_credentials_helpers import (  # noqa: F401
    approved_keychain_readers,
    isolate_host_credentials,
)


def test_a_later_cookie_name_is_tried_when_earlier_ones_are_missing(monkeypatch):
    import scripts.sidecar as sc
    from scripts.sidecar_pkg import registry_baked

    asked: list[str] = []

    def get_cookie(_domain, name, _provider=None, _mapping_value=None):
        asked.append(name)
        return "val" if name == "__Secure-session" else None

    monkeypatch.setattr("platform.system", lambda: "Linux")
    monkeypatch.delenv("OLLAMA_SESSION_TOKEN", raising=False)
    monkeypatch.delenv("OLLAMA_API_KEY", raising=False)
    monkeypatch.setattr(sc.BrowserCookieExtractor, "get_cookie", staticmethod(get_cookie))

    cards, _blocked = sc.GenericCollector.collect_provider(
        "ollama",
        registry_baked.__REGISTRY__["providers"]["ollama"],
        account_label_hints={"ollama": {"cookie:ollama/session": "user@example.com"}},
    )

    assert asked.index("session") < asked.index("__Secure-session")
    assert [card["metadata"].get("session_cookie") for card in cards] == ["val"]
