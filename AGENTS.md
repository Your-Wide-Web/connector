# AGENTS.md

Entry point for coding agents working on the Sediment connectors. Read this
file fully before changing anything.

## What this repository is

[Sediment](https://github.com/Your-Wide-Web/sediment) is a privacy-first
appliance that keeps a living, searchable, local copy of the parts of the web
a user cares about. This repository holds its **connectors**: the Python code
that fetches each source (YouTube, Wikipedia, any website...), plus a small
SDK (`sediment_connector`) they all use. Running connectors (sandboxing,
gVisor sandboxes, network exits, ingestion into `.sediment` files) is
implemented in Sediment, not here. Status: early skeleton.

The main goal of this repository: **be simple and clear enough that outside
contributors add connectors.** Every connector folder must be readable on its
own by a newcomer.

Non-negotiable principles:

- **No personal data in archives, ever.** A `.sediment` file is shareable
  as-is. Nothing archived may identify or describe the user (accounts,
  cookies, history, IP addresses, signed URLs that embed one...). Prefer
  allowlists of public fields. See [docs/archive.md](docs/archive.md).
- **Network transparency.** A connector contacts only the domains listed in
  its manifest's `network.domains`. No telemetry, analytics or "phone home".
- **Offline tests.** Tests never touch the network; the root `conftest.py`
  makes any attempt fail.
- **Boring, explicit, small.** Standard library first. Each connector folder
  has the same shape.

Read [docs/concepts.md](docs/concepts.md) for the vocabulary (source, the
three kinds, `.sediment`, storage classes).

## Repository map

| Path | Owns |
| --- | --- |
| `sdk/src/sediment_connector/` | The SDK: `kinds` (enums), `manifest` (model + validator), `connector` (the three base classes, `Edition`, `WebsiteConfig`), `archive` (`Archive`, `StagingArchive`, `MemoryArchive`), `app` (`Request`, `Response`, `Router`, `AppContext`, save jobs), `serve` (runs an application on a Unix socket, or `--dev` on TCP), `entrypoint`. Standard library only. |
| `sdk/tests/` | SDK tests. |
| `connectors/applications/<id>/` | Application connectors (custom UI in `ui/`, API in `handle`, own sandbox). Reference: `youtube`. See docs/applications.md. |
| `connectors/wikis/<id>/` | Wiki connectors (official dumps, no UI). Reference: `wikipedia`. |
| `connectors/websites/<id>/` | Website connectors. `website` is the generic one, instantiated per site. |
| `templates/<kind>/` | What `just new` copies. Contains placeholder tokens; not linted until generated. |
| `scripts/` | `validate_connectors.py` (`just validate`), `new_connector.py` (`just new`), `export_bundle.py` (`just bundle`: what Sediment embeds), `auto_update_packages.py` (`just upgrade-auto`). |
| `.github/workflows/` | `update-auto-packages.yml`: daily upgrade of `auto_update` packages (yt-dlp), committed only if `just check` passes. The only CI. |
| `tests/` | Repository-level tests: network guard, validator, generator. |
| `conftest.py` | Blocks network access in every test. |
| `docs/` | `concepts.md`, `manifest.md` (every field), `archive.md` (Archive API, staging layout v0, outbox), `applications.md` (writing an application: API, context, sandbox, UI), `architecture.md` (decisions, dependencies). |
| `shell.nix` | Pinned toolchain (same nixpkgs as the sediment repo). |

Every connector folder has exactly this shape:

```
<id>/
├── manifest.toml     what the marketplace shows and Sediment needs (docs/manifest.md)
├── README.md         what is saved (keys, storage classes), how, privacy, limitations
├── icon.svg          self-contained SVG
├── pyproject.toml    project sediment-connector-<id>, its own dependencies
├── src/sediment_connector_<id>/   __init__.py (exports the class), connector.py, py.typed
├── tests/test_<id>.py             offline tests
└── ui/             applications only: the app's UI (index.html, app.js...), served by Sediment
```

## Commands

All commands run inside the Nix shell. Enter it first:

```sh
nix-shell            # Python 3.13, uv, ruff, just
```

| Command | What it does |
| --- | --- |
| `just sync` | Installs the SDK, all connectors and dev tools into `.venv` from `uv.lock`. |
| `just fmt` | Sorts imports and formats all code in place. |
| `just lint` | `ruff check`, `ruff format --check`, `mypy --strict`. |
| `just validate` | Validates every connector folder and manifest; fails on any error. |
| `just test` | Runs every test, offline. |
| `just check` | lint, validate, test, in that order. |
| `just new <kind> <id>` | Creates `connectors/<kind>s/<id>/` from the template, formats it, updates `uv.lock`. |
| `just app-dev <id>` | Runs an application with its UI on http://127.0.0.1:8765/ (uses the network). |
| `just bundle <dir>` | Exports the connector bundle Sediment embeds. |
| `just upgrade-auto` | Upgrades `auto_update` packages in `uv.lock` (uses the network). |

**`just check` must pass before any task is considered done.** Do not report a
task as complete if it fails, and do not skip parts of it.

Faster loops: `uv run --no-sync pytest connectors/wikis/wikipedia`,
`uv run --no-sync pytest -k <name>`, `uv run --no-sync mypy`.

## Code conventions

- English only: code, comments, docs, commit messages, test names.
- Comments explain *why*, not *what*. No commented-out code.
- Python 3.13, fully typed, `mypy --strict` clean. No `Any` in public
  signatures. `# type: ignore` only with an error code, in tests, when a test
  deliberately passes a wrong type.
- Every public module, class and function has a docstring (ruff `D`, Google
  convention). Tests are exempt.
- Connectors implement exactly one of `ApplicationConnector`,
  `WikiConnector`, `WebsiteConnector`. The class must be constructible with no
  arguments; external effects (HTTP, yt-dlp...) are injected through
  constructor parameters with real defaults, so tests can pass fakes.
- Pure logic (URL parsing, URL building, metadata filtering) lives in plain
  functions, tested directly.
- Stream large content into the archive (`archive.put(key, stream, ...)`),
  never read whole files into memory. Commit periodically on long imports.
- A connector never imports another connector. Shared code goes into the SDK,
  only once at least two connectors need it.

## Testing policy

- Every behavior change ships with tests.
- Tests are **offline**: inject a fake transport (see the Wikipedia
  `FakeTransport` and the YouTube `FakeYoutubeDL`). A test that needs the
  network is a bug.
- Every connector that writes content has a test proving it archives no
  personal data.
- Bugs get a failing test first, then the fix.
- Never weaken, skip or delete a test to make it pass. If a test is wrong, say
  so explicitly and explain why in the commit.
- Test names describe behavior: `test_fetch_rejects_unknown_editions`.
- Deterministic and parallel-safe: `tmp_path` for files, no shared state, no
  sleeps.
- Test file names are unique across the repository (`test_<id>.py`): mypy
  checks all tests as top-level modules.

## Dependency policy

- Prefer the standard library and existing dependencies.
- The SDK has no runtime dependencies. Keep it that way unless the maintainer
  agrees.
- A connector's dependencies go into its own `pyproject.toml`, each with a
  one-line justification in [docs/architecture.md](docs/architecture.md), in
  the same commit.
- Run `uv lock` after changing dependencies; commit `uv.lock`.

## Boundaries: ask before doing

- Choosing or changing a license (repository or connector).
- Anything that could put personal data into an archive.
- Contacting a domain not listed in the connector's `network.domains`, or any
  telemetry.
- Changing the staging layout (docs/archive.md) or the Archive API: Sediment
  depends on them.
- Changing a connector base class contract or the manifest schema.
- Defining the website scope format (the maintainer will specify it).
- Adding runtime or sandbox code (it belongs in Sediment; `serve.py` only
  speaks HTTP on the socket Sediment gives), other CI workflows, packaging or
  release tooling.
- Adding a dependency to the SDK, or a large or native one to a connector.
- Bumping the pinned nixpkgs revision (keep it equal to the sediment repo's).

## Git workflow

- Small, focused commits, one concern per commit.
- [Conventional Commits](https://www.conventionalcommits.org/):
  `feat(sdk): ...`, `feat(connectors): ...`, `fix(youtube): ...`,
  `test: ...`, `docs: ...`, `build: ...`, `refactor: ...`, `chore: ...`.
- Each commit should leave `just check` green.

## Recipe: add a connector

Example: a wiki connector for Wiktionary.

1. **Generate.** `just new wiki wiktionary`. This creates
   `connectors/wikis/wiktionary/` with package `sediment_connector_wiktionary`
   and class `WiktionaryConnector`, and updates `uv.lock`.
2. **Manifest.** Fill every `TODO` in `manifest.toml` (see
   [docs/manifest.md](docs/manifest.md)): `summary`, `authors`, `homepage`,
   `categories`, `languages`, `network.domains`, `storage_classes`, and the
   kind table (`wiki.editions` here). Keep `license = "TODO"` unless the
   maintainer says otherwise.
3. **Pure logic first.** Put URL building, parsing and filtering in plain
   functions (e.g. a `dumps.py` next to `connector.py`) and test them.
4. **The connector.** Implement the base class methods in `connector.py`.
   Inject external effects through constructor defaults. Write only public,
   non-personal content; stream large content; commit.
5. **Tests.** In `tests/test_<id>.py`, with fakes: the happy path, every
   refusal (bad URL, unknown edition), and the no-personal-data test.
6. **README.** Fill the template's sections: what is saved (a table of keys,
   content, MIME, storage class), how it works, privacy, limitations.
7. **Icon.** Replace `icon.svg` with a simple self-contained SVG.
8. **Dependencies.** If any, add them to the connector's `pyproject.toml`,
   justify them in `docs/architecture.md`, run `uv lock`.
9. Run `just check`.
