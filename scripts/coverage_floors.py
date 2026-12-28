"""Fail a test run whose server or sidecar coverage is below its own floor.

pytest-cov's ``--cov-fail-under`` compares one combined total, so a well covered
server would hide a drop in the sidecar, and the other way round. This plugin,
registered by ``tests/conftest.py``, checks each half against the floor in
``pyproject.toml`` (``[tool.runway.coverage_floors]``). It acts only on a run
that passes ``--cov-fail-under``: a partial run has no meaningful total.
"""

import json
import tempfile
import tomllib
from pathlib import Path

import pytest

PYPROJECT = Path(__file__).resolve().parents[1] / "pyproject.toml"


def load_floors(pyproject: Path = PYPROJECT) -> dict[str, float]:
    with pyproject.open("rb") as handle:
        return tomllib.load(handle)["tool"]["runway"]["coverage_floors"]


def group_of(path: str) -> str | None:
    """The floor a measured file counts towards; ``path`` is relative to the repo.

    ``None`` for a file that belongs to neither half.
    """
    path = path.replace("\\", "/")
    if path.startswith("app/"):
        return "server"
    if path == "scripts/sidecar.py" or path.startswith(("sidecar_app/", "scripts/sidecar_pkg/")):
        return "sidecar"
    return None


def check_floors(files: dict, floors: dict[str, float]) -> list[tuple[bool, str]]:
    """Compare each group's line coverage with its floor.

    ``files`` is the ``files`` mapping of coverage's JSON report. Returns one
    ``(passed, message)`` per floor. A group with nothing measured fails, and
    so does a measured file that no group claims: a new source needs a decision
    in ``group_of``.
    """
    totals = {name: [0, 0] for name in floors}
    unclaimed = []
    for path, data in files.items():
        group = group_of(path)
        if group is None:
            unclaimed.append(path)
            continue
        total = totals[group]
        total[0] += data["summary"]["covered_lines"]
        total[1] += data["summary"]["num_statements"]

    results = []
    if unclaimed:
        results.append((False, f"FAIL coverage: no floor claims {', '.join(sorted(unclaimed))}"))
    for name, floor in floors.items():
        covered, statements = totals[name]
        if not statements:
            results.append((False, f"FAIL {name} coverage: nothing was measured"))
            continue
        percent = 100 * covered / statements
        passed = percent >= floor
        results.append(
            (
                passed,
                f"{'' if passed else 'FAIL '}{name} coverage: {percent:.2f}% "
                f"of {statements} lines (floor {floor}%)",
            )
        )
    return results


class CoverageFloors:
    """The pytest plugin. Workers of an xdist run have no combined data and skip."""

    def __init__(self) -> None:
        self.results: list[tuple[bool, str]] = []

    # pytest-cov combines the workers' data after its own run-loop wrapper
    # yields; ``tryfirst`` makes this wrapper the outer one, so it runs later.
    @pytest.hookimpl(wrapper=True, tryfirst=True)
    def pytest_runtestloop(self, session):
        result = yield
        config = session.config
        plugin = config.pluginmanager.getplugin("_cov")
        if (
            plugin is None
            or hasattr(config, "workerinput")
            or config.option.collectonly
            or not getattr(config.option, "cov_fail_under", None)
            or getattr(plugin, "cov_controller", None) is None
        ):
            return result
        with tempfile.TemporaryDirectory() as directory:
            report = Path(directory) / "coverage.json"
            plugin.cov_controller.cov.json_report(outfile=str(report), ignore_errors=True)
            files = json.loads(report.read_text(encoding="utf-8"))["files"]
        self.results = check_floors(files, load_floors())
        if not all(passed for passed, _ in self.results):
            # The same way pytest-cov turns a missed floor into a failed run.
            session.testsfailed += 1
        return result

    def pytest_terminal_summary(self, terminalreporter):
        for passed, message in self.results:
            terminalreporter.write_line(message, green=passed, red=not passed, bold=not passed)
