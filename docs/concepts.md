# Concepts

The vocabulary shared by this repository and Sediment. Short by design; keep
it precise.

## Sediment and connectors

**Sediment** is a privacy-first appliance (Raspberry Pi 5 class, on a home
network, like a NAS) that keeps a living, searchable, local copy of the parts
of the web a user cares about. It lives in its own repository.

A **connector** is the Python code that fetches one kind of content from one
source. Connectors live in this repository, one folder each. A connector only
fetches and writes content through the [archive API](archive.md). Everything
about *running* connectors is implemented in Sediment, not here: sandboxing,
Firecracker microVMs, network exits, scheduling, and ingestion into
`.sediment` files.

## Source

A **source** is a website, or one edition of it (see wikis below).

**Rule: one source = one `.sediment` file.** The `.sediment` format is
Sediment's storage format, implemented in Rust in the sediment repository.

**A `.sediment` file never contains personal data,** so it can be shared
as-is (with a friend, on a USB stick, as a torrent). Nothing a connector
archives may identify or describe the user: no account names, cookies,
tokens, history, likes, subscriptions, IP addresses, local paths or user
configuration. Only the source's public content and public metadata.

## The three kinds of sources

| | application | wiki | website |
| --- | --- | --- | --- |
| Examples | YouTube, Twitch, Dailymotion | Wikipedia, Wiktionary, other wikis | any site |
| UI | fully custom, built by the connector | none: Sediment's main UI | none: Sediment's main UI |
| Where it runs | its own Firecracker microVM | decided by Sediment | decided by Sediment |
| Content comes from | items the user saves | official dumps | crawling within a scope |
| `.sediment` files | one per application (saved content only) | one per wiki edition | one per site |
| Connector instances | one per application | one per wiki | one generic connector, instantiated per site |
| SDK base class | `ApplicationConnector` | `WikiConnector` | `WebsiteConnector` |
| Folder | `connectors/applications/` | `connectors/wikis/` | `connectors/websites/` |

### Application

A real application built entirely by its connector, with a fully custom UI
(in the connector's `ui/` folder). Examples: YouTube, Twitch, Dailymotion.

- Each application runs in its own **Firecracker microVM** with its own
  **network exit**, chosen by the user: `local` (the home connection), `vpn`
  or `proxy`. The manifest lists the exits the application supports.
- The user can **save items** (a video, a stream). Online, the app shows the
  live service; offline, it falls back to what was saved.
- Each application has its own `.sediment` file, holding **saved content
  only**.
- **User data** (accounts, history, likes, subscriptions) lives in the app's
  own SQLite database, stored elsewhere by Sediment, **never in the
  `.sediment` file**.

Contract: `accepts(url)` and `save_item(url, archive)`.

### Wiki

Wikis (Wikipedia, Wiktionary, other wikis) have **no custom UI**. All wikis
are integrated together in Sediment's main UI and searchable together.

- The connector defines where and how to fetch the **official dump**, which
  editions and dumps are available, and how to read them.
- **One `.sediment` file per wiki edition**: English Wikipedia and French
  Wikipedia are two sources, two files.
- Editions are declared in the manifest, either as a static list or as
  `dynamic` (listed by the connector at run time).

Contract: `editions()` and `fetch(edition_id, archive)`.

### Website

A full or partial copy of any website, kept up to date automatically.

- Configured by the user with the **site address** and a **scope** (which part
  of the site to copy). The scope format is not defined yet; it is a
  placeholder field (`to-be-defined`).
- **One `.sediment` file per site.**
- One **generic connector** (`connectors/websites/website`) serves every site;
  it is instantiated once per site the user adds. A dedicated website
  connector is only needed for a site that requires special handling.

Contract: `refresh(site, archive)`, where `site` is a `WebsiteConfig`
(`url`, `scope`).

## Manifest

Every connector folder has a `manifest.toml`: what the marketplace displays
(name, summary, icon, categories...) and what Sediment needs (kind,
entrypoint, network domains, storage classes, kind-specific settings). See
[manifest.md](manifest.md).

`network.domains` lists every domain a connector contacts. It is shown to the
user before installing, for privacy transparency.

## Archive, staging and storage classes

A connector writes content as **entries** into an **archive**: each entry has
a key (a URL or a title), content bytes, a MIME type, a storage class, an
optional timestamp and optional public metadata. Nothing is visible to
Sediment until the connector **commits**.

The SDK's `StagingArchive` writes a **staging directory** (an append-only log
plus content-addressed blobs) that Sediment later ingests into the source's
`.sediment` file. See [archive.md](archive.md).

The `.sediment` format has three **storage classes**:

| Storage class | For | Example |
| --- | --- | --- |
| `text` | textual content: compressed and full-text indexed | HTML, wikitext, JSON metadata |
| `media` | small binary content, read whole | images, thumbnails, audio |
| `raw-seekable` | large binary content, read by byte range (seeking) | video |
