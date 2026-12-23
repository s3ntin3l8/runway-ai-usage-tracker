"""Print every file a sidecar release must carry, one per line.

``verify-release-assets.yml`` compares this list with the GitHub release. The
names come from ``asset_names``, so a new platform is checked automatically.
"""

from __future__ import annotations

import sys

from scripts.sidecar_pkg import asset_names


def release_files(label: str) -> list[str]:
    """Primary assets and their siblings, plus the signed checksum manifest."""
    files: list[str] = []
    for name in asset_names.release_assets(label):
        files += [name, f"{name}.sha256", f"{name}.sigstore.json"]
    return [*files, asset_names.CHECKSUMS_FILE, f"{asset_names.CHECKSUMS_FILE}.sigstore.json"]


if __name__ == "__main__":
    print("\n".join(release_files(asset_names.release_label("stable", sys.argv[1]))))
