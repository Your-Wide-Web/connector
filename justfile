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

# Run an application connector for UI development: its UI and API on http://127.0.0.1:8765/. Uses the network.
app-dev id port="8765": sync
    uv run --no-sync python -m sediment_connector.serve connectors/applications/{{ id }}/manifest.toml --dev 127.0.0.1:{{ port }}

# Export every connector as the bundle Sediment embeds (catalog.json + one folder per connector).
bundle out: sync
    uv run --no-sync python -m scripts.export_bundle {{ out }}

# Upgrade, in uv.lock, the packages connectors list in `auto_update` (yt-dlp...). Uses the network.
upgrade-auto: sync
    uv lock $(uv run --no-sync python -m scripts.auto_update_packages | sed 's/^/--upgrade-package /')
    uv sync --all-packages --locked

# Fail early with a clear message outside nix-shell.
_nix:
    #!/usr/bin/env bash
    set -euo pipefail
    if [[ -z "${IN_NIX_SHELL:-}" || "${UV_PYTHON_DOWNLOADS:-}" != "never" ]]; then
        echo "error: not inside the project's nix-shell. Run 'nix-shell' first." >&2
        exit 1
    fi
