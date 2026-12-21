from pathlib import Path

import pytest

from scripts.new_connector import generate
from scripts.validate_connectors import check_connector, check_repository, main
from sediment_connector import Issue, Severity, SourceKind


def errors(issues: list[Issue]) -> dict[str, str]:
    return {
        f"{issue.path.name}:{issue.field}": issue.message
        for issue in issues
        if issue.severity is Severity.ERROR
    }


@pytest.fixture
def connectors(tmp_path: Path) -> Path:
    path = tmp_path / "connectors"
    path.mkdir()
    return path


def test_a_fresh_connector_has_no_errors(connectors: Path) -> None:
    folder = generate(SourceKind.APPLICATION, "fresh", connectors_dir=connectors)

    assert errors(check_connector(folder, import_entrypoint=False)) == {}


def test_application_needs_a_ui_folder(connectors: Path) -> None:
    folder = generate(SourceKind.APPLICATION, "no-ui", connectors_dir=connectors)
    (folder / "ui" / "README.md").unlink()

    assert errors(check_connector(folder, import_entrypoint=False)) == {
        "README.md:": "required file is missing"
    }


def test_connector_needs_tests(connectors: Path) -> None:
    folder = generate(SourceKind.WIKI, "untested", connectors_dir=connectors)
    for test in (folder / "tests").glob("test_*.py"):
        test.unlink()

    assert "tests:" in errors(check_connector(folder, import_entrypoint=False))


def test_connector_must_live_in_its_kind_folder(connectors: Path) -> None:
    folder = generate(SourceKind.WIKI, "lost", connectors_dir=connectors)
    moved = connectors / "websites" / "lost"
    moved.parent.mkdir()
    folder.rename(moved)

    assert errors(check_connector(moved, import_entrypoint=False)) == {
        "manifest.toml:kind": "a wiki connector must live in connectors/wikis/"
    }


def test_pyproject_must_match_the_manifest(connectors: Path) -> None:
    folder = generate(SourceKind.WEBSITE, "drift", connectors_dir=connectors)
    pyproject = folder / "pyproject.toml"
    text = pyproject.read_text().replace('version = "0.1.0"', 'version = "0.2.0"')
    text = text.replace("sediment-connector-drift", "drift").replace('["sediment-connector"]', "[]")
    pyproject.write_text(text)

    assert errors(check_connector(folder, import_entrypoint=False)) == {
        "pyproject.toml:project.name": "must be 'sediment-connector-drift'",
        "pyproject.toml:project.version": "must equal the manifest version '0.1.0'",
        "pyproject.toml:project.dependencies": "must include 'sediment-connector'",
    }


def test_static_wiki_editions_must_match_the_code(
    connectors: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = generate(SourceKind.WIKI, "editions-drift", connectors_dir=connectors)
    manifest = folder / "manifest.toml"
    manifest.write_text(
        manifest.read_text().replace('editions = ["en"]', 'editions = ["en", "fr"]')
    )
    monkeypatch.syspath_prepend(str(folder / "src"))

    assert errors(check_connector(folder)) == {
        "manifest.toml:wiki.editions": "must match the connector's editions(): ['en']"
    }


def test_reports_an_entrypoint_that_cannot_be_imported(connectors: Path) -> None:
    folder = generate(SourceKind.WIKI, "not-installed", connectors_dir=connectors)

    message = errors(check_connector(folder))["manifest.toml:entrypoint"]
    assert message.startswith("cannot import 'sediment_connector_not_installed'")


def test_repository_rejects_unknown_folders_and_duplicate_ids(connectors: Path) -> None:
    generate(SourceKind.WIKI, "twin", connectors_dir=connectors)
    (connectors / "plugins").mkdir()
    generate(SourceKind.APPLICATION, "other", connectors_dir=connectors)
    (connectors / "applications" / "other").rename(connectors / "applications" / "twin")

    found = errors(check_repository(connectors, import_entrypoint=False))

    assert found["plugins:"].startswith("unexpected folder")
    assert found["twin:"].startswith("id 'twin' is already used by")


def test_main_exits_non_zero_on_errors(
    connectors: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = generate(SourceKind.WIKI, "broken", connectors_dir=connectors)
    (folder / "README.md").unlink()

    assert main([str(folder)]) == 1
    output = capsys.readouterr()
    assert "description: error: file 'README.md' does not exist" in output.err
    assert output.out.startswith("validate: ")
