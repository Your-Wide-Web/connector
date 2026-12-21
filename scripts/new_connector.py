"""Create a connector folder from a template (`just new <kind> <id>`).

Copies templates/<kind>/ to connectors/<kind>s/<id>/, replacing these
placeholders in file names and contents:

| Placeholder | Example for `just new wiki my-wiki` |
| --- | --- |
| `__ID__` | `my-wiki` |
| `__NAME__` | `My Wiki` |
| `__PACKAGE__` | `sediment_connector_my_wiki` |
| `__SNAKE__` | `my_wiki` |
| `__CLASS__` | `MyWiki` |

Usage: python -m scripts.new_connector [--name NAME] [--connectors-dir DIR] KIND ID
"""

import argparse
import re
import shutil
import sys
from collections.abc import Sequence
from pathlib import Path

from sediment_connector import SourceKind, package_name
from sediment_connector.manifest import ID_PATTERN, MAX_ID_LENGTH

REPO_ROOT = Path(__file__).resolve().parent.parent
TEMPLATES_DIR = REPO_ROOT / "templates"
CONNECTORS_DIR = REPO_ROOT / "connectors"
_NAME_RE = re.compile(r"^[^\"\\\n]{1,50}$")


def placeholders(connector_id: str, name: str | None = None) -> dict[str, str]:
    """The placeholder values for a connector id (and optional display name)."""
    words = connector_id.split("-")
    return {
        "__ID__": connector_id,
        "__NAME__": name or " ".join(word.capitalize() for word in words),
        "__PACKAGE__": package_name(connector_id),
        "__SNAKE__": "_".join(words),
        "__CLASS__": "".join(word.capitalize() for word in words),
    }


def generate(
    kind: SourceKind,
    connector_id: str,
    *,
    name: str | None = None,
    templates_dir: Path = TEMPLATES_DIR,
    connectors_dir: Path = CONNECTORS_DIR,
) -> Path:
    """Create the connector folder and return its path.

    Raises:
        ValueError: If the id or name is invalid, or the id is already taken.
    """
    if len(connector_id) > MAX_ID_LENGTH or not ID_PATTERN.match(connector_id):
        raise ValueError(
            f"invalid id {connector_id!r}: use lower-case letters and digits separated by "
            f"dashes, at most {MAX_ID_LENGTH} characters"
        )
    if name is not None and not _NAME_RE.match(name):
        raise ValueError(f"invalid name {name!r}: at most 50 characters, no quotes or backslashes")
    for other in SourceKind:
        existing = connectors_dir / other.folder / connector_id
        if existing.exists():
            raise ValueError(f"id {connector_id!r} is already used by {existing}")

    values = placeholders(connector_id, name)
    source = templates_dir / kind.value
    destination = connectors_dir / kind.folder / connector_id
    for template in sorted(source.rglob("*")):
        if template.is_dir() or "__pycache__" in template.parts:
            continue
        target = destination / _fill(str(template.relative_to(source)), values)
        target.parent.mkdir(parents=True, exist_ok=True)
        if template.suffix in {".py", ".toml", ".md", ".svg", ".html", ".js", ".css"}:
            target.write_text(_fill(template.read_text("utf-8"), values), "utf-8")
        else:
            shutil.copyfile(template, target)
    return destination


def _fill(text: str, values: dict[str, str]) -> str:
    for placeholder, value in values.items():
        text = text.replace(placeholder, value)
    return text


def main(argv: Sequence[str]) -> int:
    """Parse arguments, generate, print next steps."""
    parser = argparse.ArgumentParser(description="Create a connector from a template.")
    parser.add_argument("kind", choices=[kind.value for kind in SourceKind])
    parser.add_argument("id", help="connector id, e.g. my-wiki (also the folder name)")
    parser.add_argument("--name", help="display name (default: derived from the id)")
    parser.add_argument("--connectors-dir", type=Path, default=CONNECTORS_DIR)
    args = parser.parse_args(argv)
    try:
        folder = generate(
            SourceKind(args.kind), args.id, name=args.name, connectors_dir=args.connectors_dir
        )
    except ValueError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    print(f"Created {folder}")
    print("Next: fill in every TODO (manifest.toml, README.md, code), then run `just check`.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
