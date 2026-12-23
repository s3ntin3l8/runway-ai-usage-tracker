"""Print every file a sidecar release must carry, one per line.

``verify-release-assets.yml`` compares this list with the GitHub release. The
names come from ``asset_names``, so a new platform is checked automatically.
"""

from __future__ import annotations

import re
import sys

from scripts.sidecar_pkg import asset_names


def release_files(label: str) -> list[str]:
    """Primary assets and their siblings, plus the signed checksum manifest."""
    files: list[str] = []
    for name in asset_names.release_assets(label):
        files += [name, f"{name}.sha256", f"{name}.sigstore.json"]
    return [*files, asset_names.CHECKSUMS_FILE, f"{asset_names.CHECKSUMS_FILE}.sigstore.json"]


def main(argv: list[str]) -> int:
    """Versioned releases only: ``edge`` carries extra ``.build.json`` files."""
    tag = argv[0] if len(argv) == 1 else ""
    if not re.match(r"v[0-9]", tag):
        print("usage: list_release_files <vX.Y.Z[-beta.N]>", file=sys.stderr)
        return 2
    print("\n".join(release_files(tag)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
