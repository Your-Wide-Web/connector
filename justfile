# Sediment connectors task runner. Run `just` to list recipes.
# Every recipe expects to run inside `nix-shell`.

set shell := ["bash", "-euo", "pipefail", "-c"]

# List available recipes.
default:
    @just --list --unsorted

# Install the SDK, every connector and the dev tools into .venv, exactly as locked.
sync: _nix
    uv sync --all-packages --locked

# Format all Python code in place.
fmt: _nix
    ruff check --fix --select I .
    ruff format .

# Lint: ruff (rules and formatting) and mypy --strict. Warnings are errors.
lint: sync
    ruff check .
    ruff format --check .
    uv run --no-sync mypy

# Validate every connector folder and manifest. Fails on any error; prints warnings.
validate: sync
    uv run --no-sync python -m scripts.validate_connectors

# Run every test, offline (network access fails the test).
test: sync
    uv run --no-sync pytest

# Everything, in order: lint, validate, test. Must pass before any task is considered done.
check: lint validate test
    @echo "All checks passed."

# Create a connector from a template. KIND is application, wiki or website; ID is e.g. my-wiki.
new kind id: sync
    uv run --no-sync python -m scripts.new_connector {{ kind }} {{ id }}
    ruff check --fix --select I --quiet connectors/{{ kind }}s/{{ id }}
    ruff format --quiet connectors/{{ kind }}s/{{ id }}
    uv lock
    uv sync --all-packages --locked

# Fail early with a clear message outside nix-shell.
_nix:
    #!/usr/bin/env bash
    set -euo pipefail
    if [[ -z "${IN_NIX_SHELL:-}" || "${UV_PYTHON_DOWNLOADS:-}" != "never" ]]; then
        echo "error: not inside the project's nix-shell. Run 'nix-shell' first." >&2
        exit 1
    fi
