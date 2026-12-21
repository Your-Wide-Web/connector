# Contributing a connector

Thank you! A connector teaches Sediment to keep a local copy of one more part
of the web. Each connector is one folder, so your pull request touches
nothing else.

## Before you start

Pick the kind (details in [docs/concepts.md](docs/concepts.md)):

- **application**: a service with its own UI, where the user saves items
  (videos, streams). Example: `connectors/applications/youtube`.
- **wiki**: a wiki with official dumps, shown in Sediment's main UI.
  Example: `connectors/wikis/wikipedia`.
- **website**: usually you need *nothing*: the generic connector copies any
  site. Write a dedicated one only for a site that needs special handling.

Two rules matter more than any other:

1. **No personal data in what you archive.** No accounts, cookies, history,
   IP addresses (watch for signed media URLs), contributor names. Archives
   are meant to be shared.
2. **Declare every domain you contact** in `network.domains`. Users see the
   list before installing.

## Steps

You need [Nix](https://nixos.org/download/). Then:

```sh
nix-shell
just new wiki my-wiki        # or: just new application my-app
```

This creates `connectors/wikis/my-wiki/`:

```
manifest.toml   fill in every TODO (fields: docs/manifest.md)
README.md       what is saved, how, privacy, limitations
icon.svg        replace with a simple SVG (no external links)
pyproject.toml  add your dependencies here, if any
src/sediment_connector_my_wiki/connector.py   your code
tests/test_my_wiki.py                         your tests (offline)
```

1. Fill in `manifest.toml`.
2. Write the code in `connector.py`. Read the reference connector of your kind
   first: it is short and shows every pattern (pure functions, fakes for
   tests, streaming, committing).
3. Write tests. They must work offline: pass a fake downloader or transport
   to your connector's constructor, as the reference connectors do. Network
   access fails the test.
4. Fill in the README.
5. Run `just check` until it passes. `just fmt` fixes formatting.

## Pull request checklist

- [ ] One connector per pull request, in its own folder, nothing else changed
      (except `uv.lock` and, for new dependencies, `docs/architecture.md`).
- [ ] `just check` passes.
- [ ] No `TODO` left in `manifest.toml` except `license` (warnings from
      `just validate` show leftovers).
- [ ] `network.domains` lists every domain the connector contacts.
- [ ] Nothing personal is archived, and a test proves it.
- [ ] Large content is streamed, not read into memory.
- [ ] The README has a table of what is saved (keys, content, storage class).
- [ ] Each new dependency has a one-line justification in
      `docs/architecture.md`.
- [ ] Commit messages follow [Conventional Commits](https://www.conventionalcommits.org/),
      e.g. `feat(connectors): add Wiktionary`.

Questions are welcome in an issue before you start.
