"""Print the Python packages connectors ask to keep current (`[application] auto_update`).

Usage: `python -m scripts.auto_update_packages`. One name per line, sorted.
Used by `just upgrade-auto` and the daily update workflow.
"""

import sys

from scripts.export_bundle import CONNECTORS_DIR
from sediment_connector import load_manifest


def auto_update_packages() -> list[str]:
    """Every package listed in an application manifest's `auto_update`, deduplicated."""
    names: set[str] = set()
    for path in CONNECTORS_DIR.glob("*/*/manifest.toml"):
        manifest = load_manifest(path)
        if manifest.application is not None:
            names.update(manifest.application.auto_update)
    return sorted(names)


if __name__ == "__main__":
    sys.stdout.write("".join(f"{name}\n" for name in auto_update_packages()))
