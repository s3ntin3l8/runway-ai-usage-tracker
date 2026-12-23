"""The release verification must expect exactly what the build publishes."""

from scripts.list_release_files import release_files
from scripts.sidecar_pkg import asset_names


def test_lists_every_asset_with_its_siblings_and_the_manifest():
    files = release_files("v1.0.0")

    for name in asset_names.release_assets("v1.0.0"):
        assert {name, f"{name}.sha256", f"{name}.sigstore.json"} <= set(files)
    assert {"SHA256SUMS.txt", "SHA256SUMS.txt.sigstore.json"} <= set(files)
    assert len(files) == len(set(files)) == 3 * len(asset_names.release_assets("v1.0.0")) + 2
