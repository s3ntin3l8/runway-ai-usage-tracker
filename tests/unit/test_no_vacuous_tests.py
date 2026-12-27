"""No test may be unable to fail: no ``pass``-only bodies and no unconditional skips.

Skips that depend on the platform or environment (``skipif``, ``importorskip``, a
``pytest.skip`` behind a condition) are fine.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

TESTS = Path(__file__).resolve().parents[1]
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)


def _is_vacuous(body: list[ast.stmt]) -> bool:
    return all(
        isinstance(stmt, ast.Pass)
        or (isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant))
        or (isinstance(stmt, ast.With | ast.AsyncWith) and _is_vacuous(stmt.body))
        for stmt in body
    )


def _is_skip(node: ast.expr) -> bool:
    """``pytest.mark.skip``, called or bare. ``skipif`` is a different name."""
    target = node.func if isinstance(node, ast.Call) else node
    return ast.unparse(target).endswith("mark.skip")


def _offences(source: str) -> list[str]:
    tree = ast.parse(source)
    found = []
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "pytestmark" for t in node.targets
        ):
            marks = (
                node.value.elts if isinstance(node.value, ast.List | ast.Tuple) else [node.value]
            )
            found += [f"{node.lineno}: module skip" for mark in marks if _is_skip(mark)]
        elif isinstance(node, ast.Expr) and _is_bare_skip_call(node):
            found.append(f"{node.lineno}: module skip")
    for node in ast.walk(tree):
        if not isinstance(node, (*FUNCTIONS, ast.ClassDef)):
            continue
        if any(_is_skip(d) for d in node.decorator_list):
            found.append(f"{node.lineno}: {node.name} is skipped unconditionally")
        if isinstance(node, FUNCTIONS) and node.name.startswith("test"):
            if _is_vacuous(node.body):
                found.append(f"{node.lineno}: {node.name} only passes")
            if any(isinstance(s, ast.Expr) and _is_bare_skip_call(s) for s in node.body):
                found.append(f"{node.lineno}: {node.name} is skipped unconditionally")
    return found


def _is_bare_skip_call(node: ast.Expr) -> bool:
    return isinstance(node.value, ast.Call) and ast.unparse(node.value.func) == "pytest.skip"


def test_no_test_is_vacuous_or_permanently_skipped():
    offences = [
        f"{path.relative_to(TESTS)}:{offence}"
        for path in sorted(TESTS.rglob("*.py"))
        for offence in _offences(path.read_text(encoding="utf-8"))
    ]
    assert offences == []


@pytest.mark.parametrize(
    "source",
    [
        "def test_a():\n    pass",
        'async def test_a():\n    """Doc."""\n    ...',
        "def test_a():\n    with patch():\n        pass",
        "@pytest.mark.skip(reason='x')\ndef test_a():\n    assert True",
        "@pytest.mark.skip\nclass TestA:\n    pass",
        "pytestmark = pytest.mark.skip(reason='x')",
        "pytestmark = [pytest.mark.skip]",
        "def test_a():\n    pytest.skip('x')",
        "pytest.skip('x', allow_module_level=True)",
    ],
)
def test_the_check_rejects(source):
    assert _offences(source)


@pytest.mark.parametrize(
    "source",
    [
        "def test_a():\n    assert True",
        "@pytest.mark.skipif(WINDOWS, reason='x')\ndef test_a():\n    assert True",
        "def test_a():\n    if WINDOWS:\n        pytest.skip('x')\n    assert True",
        "def test_a():\n    with pytest.raises(ValueError):\n        int('x')",
        "def helper():\n    pass",
    ],
)
def test_the_check_accepts(source):
    assert _offences(source) == []
