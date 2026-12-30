"""``scripts.sidecar.__all__`` lists every re-export and nothing that is missing.

CodeQL does not see the ``sidecar.<name>`` / ``_sidecar_attr("<name>")`` reads, so
an unlisted re-export is reported as an unused global.
"""

import ast
from pathlib import Path

from scripts import sidecar


def _reexports() -> set[str]:
    """Top-level re-exports of sidecar.py, aliased or not.

    Every ``name = module.attr`` assignment, and every name imported from a
    ``scripts`` module that sidecar.py itself never reads.
    """
    tree = ast.parse(Path(sidecar.__file__).read_text(encoding="utf-8"))
    read = {
        node.id
        for node in ast.walk(tree)
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load)
    }
    assigned = {
        target.id
        for node in tree.body
        if isinstance(node, ast.Assign)
        and isinstance(node.value, ast.Attribute)
        and isinstance(node.value.value, ast.Name)
        for target in node.targets
        if isinstance(target, ast.Name)
    }
    imported = {
        alias.asname or alias.name
        for node in tree.body
        if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("scripts")
        for alias in node.names
    }
    return assigned | (imported - read)


def test_every_reexport_is_listed_in_all():
    reexports = _reexports()
    assert reexports, "no re-exports found; has the form in sidecar.py changed?"
    assert sorted(reexports - set(sidecar.__all__)) == []


def test_every_name_in_all_exists():
    assert [name for name in sidecar.__all__ if not hasattr(sidecar, name)] == []
