"""Shared helpers for the self-update unit tests."""

import pytest


@pytest.fixture(autouse=True)
def _no_real_systemd_probe(monkeypatch):
    """The dev box running the tests is itself under systemd: never let a relaunch test probe it."""
    monkeypatch.delenv("INVOCATION_ID", raising=False)
