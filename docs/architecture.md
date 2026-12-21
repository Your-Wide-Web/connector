# Architecture

Short by design. Update it when a decision changes.

## Layout

```
sdk/                         sediment_connector: the only code shared by connectors
  kinds.py                   SourceKind, StorageClass, NetworkExit
  manifest.py                Manifest model, check_manifest, load_manifest
  connector.py               ApplicationConnector, WikiConnector, WebsiteConnector, Edition, WebsiteConfig
  archive.py                 Archive protocol, StagingArchive, MemoryArchive
  entrypoint.py              load_entrypoint
connectors/<kind>s/<id>/     one self-contained folder per connector (see AGENTS.md)
templates/<kind>/            copied by `just new <kind> <id>`
scripts/                     repository tooling: validate_connectors, new_connector
tests/                       repository-level tests (network guard, tooling)
conftest.py                  blocks network access in every test
```

Dependency direction: connectors → SDK → standard library. Connectors never
import each other. `scripts/` uses the SDK. Nothing imports `scripts/` but its
tests.

## Decisions

- **One uv workspace, one lockfile.** The SDK and every connector are
  workspace members (`members = ["sdk", "connectors/*/*"]`), so a new
  connector is picked up without editing the root `pyproject.toml`, and
  `uv sync --all-packages --locked` installs everything reproducibly. Each
  connector still declares its own dependencies in its own `pyproject.toml`.
- **Package names derive from the id**: `sediment-connector-<id>` (project),
  `sediment_connector_<id>` (import). Unique by construction, no collisions
  with PyPI names like `wikipedia`, and the default module name of the
  `uv_build` backend, so no build configuration is needed.
- **Abstract base classes, not Protocols, for connectors.** A missing method
  fails at instantiation with a message naming it, and the inheritance makes
  the kind explicit. The archive *is* a Protocol: Sediment and tests provide
  their own implementations without inheriting.
- **Dependencies are injected through constructor defaults**
  (`YouTubeConnector(youtube_dl=...)`, `WikipediaConnector(opener=...)`).
  Sediment calls the no-argument constructor; tests pass fakes. No mocking
  library is needed.
- **Validation collects issues instead of raising on the first one**, so a
  contributor fixes a manifest in one pass. Errors fail; warnings (only `TODO`
  placeholders) do not.
- **License is required in every manifest, `TODO` warns.** No license has
  been chosen for this repository yet; failing on `TODO` would block all work,
  silently accepting it would hide it.
- **Website scope is a placeholder.** Both the manifest's `website.scope` and
  `WebsiteConfig.scope` accept only `to-be-defined`, so no connector can
  depend on a format that does not exist yet.
- **Staging format: JSON Lines log + content-addressed blobs.** Append-only,
  streamable, crash-tolerant (commit records are checkpoints), readable with
  any tool, and trivial to parse from Rust. See [archive.md](archive.md).
- **Offline tests by construction.** The root `conftest.py` replaces socket
  connection and DNS functions for every test, Unix sockets excepted.
- **Templates are not code until generated.** They contain placeholder tokens
  and are excluded from ruff and mypy; `tests/test_new_connector.py`
  generates each kind and runs ruff, mypy --strict, the validator and the
  generated tests on the result.

## Toolchain pinning

- `shell.nix` pins the same nixpkgs revision as the sediment repository
  (nixos-25.11). No flakes. It provides Python 3.13, uv, ruff and just.
- `UV_PYTHON` points uv at the nix Python and `UV_PYTHON_DOWNLOADS=never`
  forbids it from downloading another one. uv does fetch PyPI packages
  (pinned in `uv.lock`).
- ruff comes from nixpkgs, not PyPI: the PyPI wheel is a prebuilt executable
  that does not run on NixOS without nix-ld.

## Dependencies

Every dependency, with its justification. Add a line here when adding one.

### SDK (runtime)

None: standard library only (`tomllib`, `json`, `hashlib`, `dataclasses`,
`abc`). The SDK runs inside every sandbox, so it stays small and auditable; a
validation library such as pydantic would be the biggest dependency of most
connectors.

### Connectors (runtime)

- `yt-dlp` (YouTube): extraction and download. YouTube changes often and
  yt-dlp keeps up; reimplementing it is not realistic. Pure Python.
- Wikipedia and Website: standard library only (`urllib`, `bz2`,
  `xml.etree`).

### Development only

- `mypy`: strict type checking (`mypy --strict`).
- `pytest`: test runner.
- `ruff`: linting and formatting (from nixpkgs).
- `uv_build`: build backend for the workspace members (uv's own).
