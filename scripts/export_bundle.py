"""Export every valid connector as the bundle Sediment embeds.

Usage: `python -m scripts.export_bundle OUT_DIR` (or `just bundle OUT_DIR`).

Layout written to OUT_DIR (replaced if it exists):

    catalog.json            every connector's manifest as JSON (Sediment never parses TOML)
    <id>/manifest.toml
    <id>/README.md
    <id>/icon.svg
    <id>/src/...            the connector's package
    <id>/ui/...             applications only
    <id>/deps/...           its Python dependencies, SDK included, exactly as locked

Dependencies must be pure Python: the bundle is shared by every architecture
(the box is ARM, developers are often on x86). A compiled extension fails the
export.
"""

import json
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Final

from scripts.validate_connectors import check_connector
from sediment_connector import JSONValue, Manifest, Severity, load_manifest

REPO_ROOT: Final = Path(__file__).resolve().parent.parent
CONNECTORS_DIR: Final = REPO_ROOT / "connectors"
CATALOG_FORMAT: Final = 1
"""Version of `catalog.json`; bumped when Sediment would misread the new shape."""

_COMPILED_SUFFIXES: Final = (".so", ".pyd", ".dylib")


class ExportError(RuntimeError):
    """The bundle cannot be produced."""


def catalog_entry(manifest: Manifest) -> dict[str, JSONValue]:
    """The JSON shape of a manifest in `catalog.json`."""
    entry: dict[str, JSONValue] = {
        "id": manifest.id,
        "name": manifest.name,
        "kind": manifest.kind.value,
        "version": manifest.version,
        "summary": manifest.summary,
        "description": _description(manifest),
        "authors": list(manifest.authors),
        "license": manifest.license,
        "homepage": manifest.homepage,
        "repository": manifest.repository,
        "icon": manifest.icon,
        "entrypoint": manifest.entrypoint,
        "categories": list(manifest.categories),
        "tags": list(manifest.tags),
        "languages": list(manifest.languages),
        "min_sediment_version": manifest.min_sediment_version,
        "storage_classes": [storage.value for storage in manifest.storage_classes],
        "network_domains": list(manifest.network_domains),
    }
    if manifest.application is not None:
        entry["application"] = {
            "network_exits": [exit_.value for exit_ in manifest.application.network_exits],
            "auto_update": list(manifest.application.auto_update),
        }
    if manifest.wiki is not None:
        editions = manifest.wiki.editions
        entry["wiki"] = {"editions": editions if isinstance(editions, str) else list(editions)}
    if manifest.website is not None:
        entry["website"] = {"url": manifest.website.url, "scope": manifest.website.scope}
    return entry


def _description(manifest: Manifest) -> str:
    # `description` is inline Markdown or the path of a Markdown file.
    candidate = manifest.folder / manifest.description
    if manifest.description.endswith(".md") and candidate.is_file():
        return candidate.read_text("utf-8")
    return manifest.description


def export_connector(manifest: Manifest, target: Path) -> None:
    """Copy one connector and install its dependencies into `target`."""
    folder = manifest.folder
    target.mkdir(parents=True)
    for name in ("manifest.toml", "README.md", manifest.icon):
        shutil.copy2(folder / name, target / name)
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc")
    shutil.copytree(folder / "src", target / "src", ignore=ignore)
    if (folder / "ui").is_dir():
        shutil.copytree(folder / "ui", target / "ui", ignore=ignore)
    _install_dependencies(manifest, target / "deps")


def _install_dependencies(manifest: Manifest, deps: Path) -> None:
    project = f"sediment-connector-{manifest.id}"
    exported = _run(
        [
            "uv",
            "export",
            "--package",
            project,
            "--frozen",
            "--no-dev",
            "--no-hashes",
            "--no-emit-project",
            "--no-editable",
            "--format",
            "requirements.txt",
        ]
    )
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as requirements:
        requirements.write(exported)
    try:
        _run(
            [
                "uv",
                "pip",
                "install",
                "--quiet",
                "--no-deps",
                "--target",
                str(deps),
                "--python",
                sys.executable,
                "-r",
                requirements.name,
            ]
        )
    finally:
        Path(requirements.name).unlink()
    compiled = [path for path in deps.rglob("*") if path.suffix in _COMPILED_SUFFIXES]
    if compiled:
        names = ", ".join(str(path.relative_to(deps)) for path in compiled[:5])
        raise ExportError(f"{manifest.id}: dependencies must be pure Python, found {names}")
    for cache in deps.rglob("__pycache__"):
        shutil.rmtree(cache)
    # Console scripts and data files (man pages) are never used by Sediment.
    for unused in ("bin", "share"):
        shutil.rmtree(deps / unused, ignore_errors=True)


def _run(command: list[str]) -> str:
    result = subprocess.run(command, cwd=REPO_ROOT, check=False, capture_output=True, text=True)
    if result.returncode != 0:
        raise ExportError(f"{' '.join(command[:3])} failed:\n{result.stderr}")
    return result.stdout


def export_bundle(out_dir: Path) -> list[str]:
    """Export every connector without validation errors. Returns the exported ids."""
    manifests: list[Manifest] = []
    for manifest_path in sorted(CONNECTORS_DIR.glob("*/*/manifest.toml")):
        issues = check_connector(manifest_path.parent)
        errors = [issue for issue in issues if issue.severity is Severity.ERROR]
        if errors:
            raise ExportError("\n".join(str(issue) for issue in errors))
        manifests.append(load_manifest(manifest_path))

    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)
    for manifest in manifests:
        export_connector(manifest, out_dir / manifest.id)
    catalog = {
        "format": CATALOG_FORMAT,
        "connectors": [catalog_entry(manifest) for manifest in manifests],
    }
    (out_dir / "catalog.json").write_text(
        json.dumps(catalog, ensure_ascii=False, indent=2) + "\n", "utf-8"
    )
    return [manifest.id for manifest in manifests]


def main(argv: Sequence[str]) -> int:
    """Command-line entry point."""
    if len(argv) != 1:
        print("usage: python -m scripts.export_bundle OUT_DIR", file=sys.stderr)
        return 2
    try:
        exported = export_bundle(Path(argv[0]).resolve())
    except ExportError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    print(f"exported {len(exported)} connectors: {', '.join(exported)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
