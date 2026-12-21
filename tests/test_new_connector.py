import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.new_connector import generate, main, placeholders
from scripts.validate_connectors import REPO_ROOT, check_connector
from sediment_connector import Severity, SourceKind

PLACEHOLDERS = ("__ID__", "__NAME__", "__PACKAGE__", "__SNAKE__", "__CLASS__")


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    """A scratch repository root with the real tool configuration and conftest."""
    shutil.copy(REPO_ROOT / "pyproject.toml", tmp_path / "pyproject.toml")
    shutil.copy(REPO_ROOT / "conftest.py", tmp_path / "conftest.py")
    (tmp_path / "connectors").mkdir()
    return tmp_path


def run(command: list[str], cwd: Path, src: Path) -> None:
    env = {**os.environ, "PYTHONPATH": str(src), "MYPYPATH": str(src)}
    result = subprocess.run(command, cwd=cwd, env=env, capture_output=True, text=True)
    assert result.returncode == 0, f"{' '.join(command)}\n{result.stdout}\n{result.stderr}"


def test_placeholder_values() -> None:
    assert placeholders("my-wiki") == {
        "__ID__": "my-wiki",
        "__NAME__": "My Wiki",
        "__PACKAGE__": "sediment_connector_my_wiki",
        "__SNAKE__": "my_wiki",
        "__CLASS__": "MyWiki",
    }
    assert placeholders("my-wiki", "MyWiki 2")["__NAME__"] == "MyWiki 2"


@pytest.mark.parametrize("kind", list(SourceKind))
def test_generated_connector_passes_every_check(
    kind: SourceKind, workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    connector_id = f"generated-{kind.value}"
    folder = generate(kind, connector_id, connectors_dir=workspace / "connectors")
    src = folder / "src"

    assert folder == workspace / "connectors" / kind.folder / connector_id
    for path in folder.rglob("*"):
        text = path.name if path.is_dir() else path.name + path.read_text("utf-8")
        assert not any(token in text for token in PLACEHOLDERS), path

    monkeypatch.syspath_prepend(str(src))
    issues = check_connector(folder)
    assert [str(issue) for issue in issues if issue.severity is Severity.ERROR] == []
    assert {issue.field for issue in issues} == {"license", "summary", "authors[0]"}

    ruff = shutil.which("ruff")
    assert ruff is not None, "ruff must be on PATH (run inside nix-shell)"
    # `just new` formats the result: long ids can make lines too long otherwise.
    run([ruff, "format", str(folder)], workspace, src)
    run([ruff, "check", str(folder)], workspace, src)
    run([ruff, "format", "--check", str(folder)], workspace, src)
    run([sys.executable, "-m", "mypy", str(src), str(folder / "tests")], workspace, src)
    run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(folder)],
        workspace,
        src,
    )


def test_refuses_an_id_already_used_by_another_kind(workspace: Path) -> None:
    generate(SourceKind.WIKI, "taken", connectors_dir=workspace / "connectors")

    with pytest.raises(ValueError, match="already used"):
        generate(SourceKind.WEBSITE, "taken", connectors_dir=workspace / "connectors")


@pytest.mark.parametrize("bad_id", ["My-Wiki", "my_wiki", "-x", "x" * 41, ""])
def test_refuses_invalid_ids(bad_id: str, workspace: Path) -> None:
    with pytest.raises(ValueError, match="invalid id"):
        generate(SourceKind.WIKI, bad_id, connectors_dir=workspace / "connectors")


def test_refuses_names_that_would_break_the_files(workspace: Path) -> None:
    with pytest.raises(ValueError, match="invalid name"):
        generate(SourceKind.WIKI, "ok", name='Say "hi"', connectors_dir=workspace / "connectors")


def test_command_line_reports_errors_without_a_traceback(
    workspace: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    connectors = str(workspace / "connectors")

    assert main(["wiki", "fine", "--connectors-dir", connectors]) == 0
    assert main(["wiki", "fine", "--connectors-dir", connectors]) == 1
    assert "already used" in capsys.readouterr().err
