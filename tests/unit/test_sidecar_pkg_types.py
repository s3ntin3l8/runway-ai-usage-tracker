"""The sidecar package must type-check, and the required CI check must say so.

The shared workflow's ``type-and-test`` job runs ``mypy .``, which excludes
``scripts/``. It runs the whole suite too, so this test is what makes a type
error in ``scripts/sidecar_pkg`` fail a required check.
"""

from __future__ import annotations

import subprocess
import sys

import pytest

from scripts import dev_checks as dc


def test_sidecar_package_type_checks():
    # Only the jobs that install the test requirements alone lack mypy.
    pytest.importorskip("mypy")
    result = subprocess.run(
        [sys.executable, *dc.SIDECAR_MYPY_ARGS],
        cwd=dc.ROOT,
        env=dc.without_git_env(),
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
