# Sediment connectors

Connectors for [Sediment](https://github.com/Your-Wide-Web/sediment), the
privacy-first appliance that keeps a living, searchable, local copy of the
parts of the web you care about. A connector is the Python code that fetches
one source: YouTube, Wikipedia, any website. Each one lives in its own small
folder, so adding one is a self-contained pull request.

**Status: early skeleton.** The SDK (manifest, connector contracts, archive
API) and three reference connectors exist:

| Connector | Kind | State |
| --- | --- | --- |
| [YouTube](connectors/applications/youtube) | application | saves a video by URL (yt-dlp) |
| [Wikipedia](connectors/wikis/wikipedia) | wiki | imports en, fr, de from the official dumps |
| [Website](connectors/websites/website) | website | configuration only; crawling not implemented yet |

Running connectors (sandboxes, microVMs, ingestion into `.sediment` files) is
Sediment's job and is not part of this repository.

## Development environment

Requires [Nix](https://nixos.org/download/) (no flakes needed).

```sh
nix-shell
```

This provides Python 3.13, uv, ruff and `just`, from the same pinned nixpkgs
revision as Sediment. uv uses that Python and never downloads one; it fetches
Python packages from PyPI as pinned in `uv.lock`.

## Commands

```sh
just check               # lint (ruff, mypy --strict), validate manifests, offline tests
just new wiki my-wiki    # start a new connector from a template
```

Run `just` to list every recipe. Contributors: read
[CONTRIBUTING.md](CONTRIBUTING.md). Coding agents: start with
[AGENTS.md](AGENTS.md). Concepts: [docs/concepts.md](docs/concepts.md).

## License

TODO: no license has been chosen yet. The maintainer will decide, for this
repository and for the reference connectors (whose manifests say
`license = "TODO"`).
