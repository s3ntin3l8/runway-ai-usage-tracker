"""The loop-thread allowlist only shrinks (#1480)."""

import ast
from pathlib import Path

from tests.fixtures.loop_db_guard import ROOT, allowlist


def test_no_endpoint_or_core_module_is_allowlisted() -> None:
    assert [e for e in allowlist() if e.startswith(("app/api/", "app/core/"))] == []


def test_every_allowlisted_function_exists() -> None:
    for entry in sorted(allowlist()):
        path, name = entry.rsplit(":", 1)
        tree = ast.parse((Path(ROOT) / path).read_text())
        defined = {n.name for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef)}
        assert name in defined, f"{entry} is no longer an async function: remove it"
