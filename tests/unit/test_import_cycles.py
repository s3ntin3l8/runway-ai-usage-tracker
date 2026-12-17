"""Guard against import cycles between modules under ``app/``.

The graph includes function-local imports, so a cycle cannot be hidden by
deferring an import into a function body. Imports under ``if TYPE_CHECKING:``
never run and are excluded.
"""

import ast
from collections.abc import Iterator
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]

# Modules that must each form their own strongly connected component. Extend
# this list when another cycle is broken.
ACYCLIC_MODULES = [
    "app.services.accumulator",
    "app.services.accumulator_upsert",
    "app.services.latest_usage_contributions",
    "app.services.source_commands",
    "app.services.source_controls",
    "app.services.token_cache",
    "app.services.token_cache_sources",
    "app.services.token_cache_store",
    "app.services.account_merges",
    "app.services.account_unmerge",
    "app.services.queries.chart_percent",
    "app.services.queries.snapshots",
    "app.services.claude_verification",
    "app.services.collectors.anthropic_console",
]


def _module_name(path: Path) -> str:
    parts = path.relative_to(REPO_ROOT).with_suffix("").parts
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def _is_type_checking(test: ast.expr) -> bool:
    if isinstance(test, ast.Name):
        return test.id == "TYPE_CHECKING"
    return isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING"


def _runtime_imports(node: ast.AST) -> Iterator[ast.Import | ast.ImportFrom]:
    if isinstance(node, ast.Import | ast.ImportFrom):
        yield node
        return
    if isinstance(node, ast.If) and _is_type_checking(node.test):
        children: list[ast.AST] = list(node.orelse)
    else:
        children = list(ast.iter_child_nodes(node))
    for child in children:
        yield from _runtime_imports(child)


def _imported_modules(source: str, module: str, is_package: bool, known: set[str]) -> Iterator[str]:
    for node in _runtime_imports(ast.parse(source)):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names if alias.name in known)
            continue
        base = node.module or ""
        if node.level:
            package = module.split(".") if is_package else module.split(".")[:-1]
            prefix = package[: len(package) - (node.level - 1)]
            base = ".".join(prefix + ([base] if base else []))
        for alias in node.names:
            # ``from pkg import name`` imports the submodule when there is one,
            # otherwise it reads an attribute of ``pkg``.
            submodule = f"{base}.{alias.name}"
            if submodule in known:
                yield submodule
            elif base in known:
                yield base


def _import_graph() -> dict[str, set[str]]:
    paths = {_module_name(p): p for p in (REPO_ROOT / "app").rglob("*.py")}
    known = set(paths)
    return {
        module: set(
            _imported_modules(
                path.read_text(encoding="utf-8"), module, path.name == "__init__.py", known
            )
        )
        for module, path in paths.items()
    }


def _strongly_connected_components(graph: dict[str, set[str]]) -> list[set[str]]:
    """Tarjan's algorithm."""
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    stack: list[str] = []
    components: list[set[str]] = []

    def visit(node: str) -> None:
        index[node] = low[node] = len(index)
        stack.append(node)
        for target in sorted(graph[node]):
            if target not in index:
                visit(target)
                low[node] = min(low[node], low[target])
            elif target in stack:
                low[node] = min(low[node], index[target])
        if low[node] == index[node]:
            start = stack.index(node)
            components.append(set(stack[start:]))
            del stack[start:]

    for node in sorted(graph):
        if node not in index:
            visit(node)
    return components


def test_import_graph_sees_local_imports_but_not_type_checking_ones():
    source = """
from typing import TYPE_CHECKING
if TYPE_CHECKING:
    import pkg.typing_only
else:
    from pkg import otherwise
def f():
    from . import sibling
    from pkg.sibling import name
"""
    known = {"pkg", "pkg.typing_only", "pkg.otherwise", "pkg.sibling"}

    assert set(_imported_modules(source, "pkg.mod", False, known)) == {
        "pkg.otherwise",
        "pkg.sibling",
    }


def test_listed_modules_are_not_in_an_import_cycle():
    graph = _import_graph()
    assert set(ACYCLIC_MODULES) <= set(graph), "a listed module no longer exists"

    cycles = [
        sorted(component)
        for component in _strongly_connected_components(graph)
        if len(component) > 1 and component & set(ACYCLIC_MODULES)
    ]

    assert not cycles, f"import cycles through listed modules: {cycles}"
