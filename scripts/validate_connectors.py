"""Validate every connector folder (`just validate`). Exits with status 1 on any error.

On top of the manifest rules (sediment_connector.manifest), this checks what
the repository layout requires: the folder shape, the kind folder, the
`pyproject.toml`, and that the entrypoint imports and can be instantiated.

Usage: python -m scripts.validate_connectors [CONNECTOR_FOLDER ...]
"""

import re
import sys
import tomllib
from collections.abc import Sequence
from pathlib import Path

from sediment_connector import (
    EntrypointError,
    Issue,
    Manifest,
    Severity,
    SourceKind,
    WikiConnector,
    check_manifest,
    load_entrypoint,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
CONNECTORS_DIR = REPO_ROOT / "connectors"
SDK_PROJECT = "sediment-connector"


def check_connector(folder: Path, *, import_entrypoint: bool = True) -> list[Issue]:
    """Every issue of one connector folder, manifest included."""
    manifest_path = folder / "manifest.toml"
    manifest, issues = check_manifest(manifest_path)
    if manifest is None:
        return issues

    def error(path: Path, field: str, message: str) -> None:
        issues.append(Issue(path, field, message))

    if folder.parent.name != manifest.kind.folder:
        error(
            manifest_path,
            "kind",
            f"a {manifest.kind.value} connector must live in connectors/{manifest.kind.folder}/",
        )

    required = ["README.md", "pyproject.toml", f"src/{manifest.package}/__init__.py"]
    if manifest.kind is SourceKind.APPLICATION:
        required.append("ui/README.md")
    for relative in required:
        if not (folder / relative).is_file():
            error(folder / relative, "", "required file is missing")
    if not any((folder / "tests").glob("test_*.py")):
        error(folder / "tests", "", "at least one tests/test_*.py file is required")

    pyproject = folder / "pyproject.toml"
    if pyproject.is_file():
        issues.extend(_check_pyproject(pyproject, manifest))

    if import_entrypoint:
        issues.extend(_check_entrypoint(manifest))
    return issues


def check_repository(connectors_dir: Path, *, import_entrypoint: bool = True) -> list[Issue]:
    """Every issue of every connector under `connectors_dir`."""
    issues: list[Issue] = []
    kind_folders = {kind.folder for kind in SourceKind}
    seen: dict[str, Path] = {}
    for entry in sorted(connectors_dir.iterdir()):
        if not entry.is_dir():
            continue
        if entry.name not in kind_folders:
            expected = ", ".join(sorted(kind_folders))
            issues.append(Issue(entry, "", f"unexpected folder; expected one of: {expected}"))
            continue
        for folder in sorted(entry.iterdir()):
            if not folder.is_dir() or folder.name.startswith((".", "__")):
                continue
            if folder.name in seen:
                issues.append(
                    Issue(folder, "", f"id {folder.name!r} is already used by {seen[folder.name]}")
                )
            seen[folder.name] = folder
            issues.extend(check_connector(folder, import_entrypoint=import_entrypoint))
    return issues


def _check_pyproject(path: Path, manifest: Manifest) -> list[Issue]:
    try:
        project = tomllib.loads(path.read_text("utf-8")).get("project", {})
    except tomllib.TOMLDecodeError as error:
        return [Issue(path, "", f"invalid TOML: {error}")]
    issues = []
    expected_name = f"{SDK_PROJECT}-{manifest.id}"
    if project.get("name") != expected_name:
        issues.append(Issue(path, "project.name", f"must be {expected_name!r}"))
    if project.get("version") != manifest.version:
        issues.append(
            Issue(path, "project.version", f"must equal the manifest version {manifest.version!r}")
        )
    dependencies = project.get("dependencies", [])
    names = {re.split(r"[\s<>=!~;\[(]", str(dep), maxsplit=1)[0] for dep in dependencies}
    if SDK_PROJECT not in names:
        issues.append(Issue(path, "project.dependencies", f"must include {SDK_PROJECT!r}"))
    auto_update = manifest.application.auto_update if manifest.application else ()
    for package in auto_update:
        if package not in names:
            issues.append(
                Issue(
                    manifest.path,
                    "application.auto_update",
                    f"{package!r} is not a dependency in pyproject.toml",
                )
            )
    return issues


def _check_entrypoint(manifest: Manifest) -> list[Issue]:
    try:
        connector_class = load_entrypoint(manifest)
    except EntrypointError as error:
        return [Issue(manifest.path, "entrypoint", str(error))]
    try:
        # Sediment instantiates connectors without arguments.
        connector = connector_class()
    except Exception as error:
        return [Issue(manifest.path, "entrypoint", f"cannot be instantiated: {error!r}")]
    if manifest.wiki is not None and manifest.wiki.editions != "dynamic":
        assert isinstance(connector, WikiConnector)
        listed = sorted(edition.id for edition in connector.editions())
        if listed != sorted(manifest.wiki.editions):
            return [
                Issue(
                    manifest.path,
                    "wiki.editions",
                    f"must match the connector's editions(): {listed}",
                )
            ]
    return []


def main(argv: Sequence[str]) -> int:
    """Print every issue; return 1 if there is any error."""
    if argv:
        folders = [Path(arg) for arg in argv]
        issues = [issue for folder in folders for issue in check_connector(folder)]
    else:
        issues = check_repository(CONNECTORS_DIR)
    for issue in issues:
        print(_relative(issue), file=sys.stderr)
    errors = sum(issue.severity is Severity.ERROR for issue in issues)
    warnings = len(issues) - errors
    print(f"validate: {errors} error(s), {warnings} warning(s)")
    return 1 if errors else 0


def _relative(issue: Issue) -> str:
    try:
        path = issue.path.resolve().relative_to(Path.cwd())
    except ValueError:
        path = issue.path
    return str(Issue(path, issue.field, issue.message, issue.severity))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
