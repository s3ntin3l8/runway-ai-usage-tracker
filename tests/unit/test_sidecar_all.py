"""``scripts.sidecar.__all__`` lists every re-export and nothing that is missing.

CodeQL does not see the ``sidecar.<name>`` / ``_sidecar_attr("<name>")`` reads, so
an unlisted re-export is reported as an unused global.
"""

import ast
from pathlib import Path

from scripts import sidecar


def _reexports() -> set[str]:
    """Names bound at the top level of sidecar.py as ``name = module.name``."""
    tree = ast.parse(Path(sidecar.__file__).read_text(encoding="utf-8"))
    return {
        target.id
        for node in tree.body
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Attribute)
        for target in node.targets
        if isinstance(target, ast.Name) and target.id == node.value.attr
    }


def test_every_reexport_is_listed_in_all():
    reexports = _reexports()
    assert reexports, "no re-exports found; has the form in sidecar.py changed?"
    assert sorted(reexports - set(sidecar.__all__)) == []


def test_every_name_in_all_exists():
    assert [name for name in sidecar.__all__ if not hasattr(sidecar, name)] == []
