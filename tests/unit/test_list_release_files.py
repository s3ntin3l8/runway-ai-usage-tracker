"""The release verification must expect exactly what the build publishes."""

import pytest

from scripts.list_release_files import main, release_files
from scripts.sidecar_pkg import asset_names


def test_lists_every_asset_with_its_siblings_and_the_manifest():
    files = release_files("v1.0.0")

    for name in asset_names.release_assets("v1.0.0"):
        assert {name, f"{name}.sha256", f"{name}.sigstore.json"} <= set(files)
    assert {"SHA256SUMS.txt", "SHA256SUMS.txt.sigstore.json"} <= set(files)
    assert len(files) == len(set(files)) == 3 * len(asset_names.release_assets("v1.0.0")) + 2


def test_cli_prints_the_list_for_a_version_tag(capsys):
    assert main(["v1.0.0"]) == 0
    assert capsys.readouterr().out.splitlines() == release_files("v1.0.0")


@pytest.mark.parametrize("argv", [["edge"], ["vfoo"], ["v"], [""], []])
def test_cli_rejects_anything_but_a_version_tag(argv, capsys):
    assert main(argv) == 2
    assert capsys.readouterr().out == ""
