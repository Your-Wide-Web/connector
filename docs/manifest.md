# Manifest (`manifest.toml`)

Every connector folder has a `manifest.toml`. It holds what the marketplace
displays and what Sediment needs to run the connector. It is parsed with the
standard library's `tomllib` and validated by the SDK
(`sediment_connector.check_manifest` / `load_manifest`); `just validate` runs
the validation on every connector, plus the repository checks listed at the
end.

## Example

```toml
id = "youtube"
name = "YouTube"
kind = "application"
version = "0.1.0"
summary = "Save YouTube videos with their thumbnail and public metadata, to watch offline."
description = "README.md"
authors = ["Sediment contributors"]
license = "TODO"
homepage = "https://www.youtube.com"
repository = "https://github.com/Your-Wide-Web/connector"
icon = "icon.svg"
entrypoint = "sediment_connector_youtube:YouTubeConnector"
categories = ["video"]
tags = ["video", "yt-dlp"]
languages = ["mul"]
min_sediment_version = "0.1.0"
storage_classes = ["text", "media", "raw-seekable"]

[network]
domains = ["youtube.com", "*.youtube.com", "youtu.be", "*.googlevideo.com", "*.ytimg.com"]

[application]
network_exits = ["local", "vpn", "proxy"]
```

## Top-level fields

"Shown" says whether the marketplace displays the field to users.

| Field | Type | Required | Shown | Rules |
| --- | --- | --- | --- | --- |
| `id` | string | yes | no | Slug: lower-case letters and digits separated by single dashes, starts with a letter, at most 40 characters. **Must equal the folder name.** Unique across all kinds. The Python package is derived from it: `sediment_connector_<id>` with dashes as underscores. |
| `name` | string | yes | yes (title) | One line, at most 50 characters. |
| `kind` | string | yes | yes (badge) | `application`, `wiki` or `website`. See [concepts.md](concepts.md). |
| `version` | string | yes | yes | Semantic version `MAJOR.MINOR.PATCH` (optional `-pre`/`+build`). Must equal `project.version` in the connector's `pyproject.toml`. |
| `summary` | string | yes | yes (card) | One line, at most 120 characters. |
| `description` | string | yes | yes (detail page) | Either a path to a Markdown file in the connector folder (a single line ending in `.md`, usually `README.md`; must exist), or inline Markdown of at most 2000 characters. |
| `authors` | list of strings | yes | yes | Non-empty. Names or handles; contact details are optional and public. |
| `license` | string | yes | yes | SPDX license expression chosen by the connector's author (`MIT`, `GPL-3.0-or-later`, `MIT OR Apache-2.0`). `TODO` is accepted with a **warning** (see below). |
| `homepage` | string | yes | yes (link) | `https://` URL of the source (e.g. the website the connector fetches). |
| `repository` | string | no | yes (link) | `https://` URL of the connector's code. |
| `icon` | string | yes | yes | Path to an `.svg` file in the connector folder, at most 64 KiB, that loads nothing external (no `http(s):`/`//` in `href`, `src` or `url()`, no `@import`): the UI that shows it never goes online. |
| `entrypoint` | string | yes | no | `package.module:ClassName` of the connector class, inside the connector's own package. Sediment instantiates it with no arguments. |
| `categories` | list of strings | yes | yes (filters) | 1 to 3 of: `video`, `music`, `streaming`, `encyclopedia`, `dictionary`, `reference`, `news`, `forum`, `blog`, `education`, `general`. The list lives in `sediment_connector.manifest.CATEGORIES`; adding one is an SDK change. |
| `tags` | list of strings | no | yes (search) | At most 10, lower-case words separated by dashes. |
| `languages` | list of strings | yes | yes (filters) | Languages of the content, as BCP 47 tags (`en`, `pt-BR`). `mul` means many languages. |
| `min_sediment_version` | string | yes | no | Oldest Sediment version (semver) that can run this connector. |
| `storage_classes` | list of strings | yes | no | Storage classes the connector writes: `text`, `media`, `raw-seekable` (see [archive.md](archive.md)). Non-empty. |

Every list rejects duplicates. Unknown fields are errors, to catch typos.

## `[network]` (required)

| Field | Type | Rules |
| --- | --- | --- |
| `domains` | list of strings | Every domain the connector contacts, **shown to the user before installing** for privacy transparency. Lower-case host names; `*.example.org` matches any subdomain of `example.org` but not `example.org` itself. Must be non-empty, except for a generic website connector (`website.url = ""`), which contacts only the site the user adds. |

## Kind-specific tables

Exactly one is required: the one matching `kind`. The other two are errors.

### `[application]`

| Field | Type | Rules |
| --- | --- | --- |
| `network_exits` | list of strings | Network exits the application supports, among `local`, `vpn`, `proxy`. Non-empty. The user picks one per application; Sediment routes the sandbox's traffic accordingly. |
| `auto_update` | list of strings | Optional. Python packages (dependencies of the connector) that Sediment keeps at their latest version on the box, e.g. `["yt-dlp"]`: at app start and daily, inside the app's sandbox, with rollback if the new version fails to import. Use it only for packages that must track a fast-moving site. |

### `[wiki]`

| Field | Type | Rules |
| --- | --- | --- |
| `editions` | list of strings, or `"dynamic"` | Either the static list of edition ids (lower-case words separated by `-` or `_`, e.g. `["en", "fr", "zh-yue"]`), which `just validate` checks against the connector's `editions()`; or the string `"dynamic"` when the connector discovers editions at run time. Each edition is a separate source with its own `.sediment` file. |

### `[website]`

| Field | Type | Rules |
| --- | --- | --- |
| `url` | string | Empty (`""`) for a generic connector: the user enters the site address when adding a site. Non-empty for a connector dedicated to one site: an `http(s)://` URL without credentials, whose host must be covered by `network.domains`. |
| `scope` | string | Which part of the site to copy. **The format is not defined yet:** the only accepted value is the placeholder `"to-be-defined"`. |

## Errors and warnings

Validation reports every problem at once, each as `file: field: severity:
message`, for example:

```
connectors/wikis/wikipedia/manifest.toml: version: error: '1.0' is not a semantic version like '1.2.3'
```

- **Errors** fail `just validate` (and `load_manifest` raises
  `ManifestError`).
- **Warnings** are printed but do not fail. There is one kind: a `TODO`
  placeholder left in `license`, `name`, `summary`, `description` or
  `authors`. Decision: `license` is required and chosen by each connector's
  author, but this repository has no license yet, so the reference connectors
  use `TODO`. A warning keeps that visible without blocking work; publishing
  to the marketplace will require a real SPDX expression (to be enforced
  when publishing exists).

## Repository checks (`just validate` only)

On top of the manifest rules, `scripts/validate_connectors.py` checks the
folder:

- it lives in the folder of its kind (`connectors/applications/`,
  `connectors/wikis/`, `connectors/websites/`), and its id is unique across
  kinds; no other folders exist under `connectors/`;
- it has `README.md`, `pyproject.toml`, `src/<package>/__init__.py`, at least
  one `tests/test_*.py`, and, for applications, `ui/README.md`;
- `pyproject.toml` has `project.name = "sediment-connector-<id>"`, the same
  `version` as the manifest, and depends on `sediment-connector`;
- the `entrypoint` imports, is a concrete subclass of the kind's base class
  (`ApplicationConnector`, `WikiConnector`, `WebsiteConnector`) and can be
  instantiated with no arguments;
- for a wiki with static editions, `editions()` returns exactly the
  manifest's list.
