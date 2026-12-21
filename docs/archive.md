# The save system: Archive API and staging layout

Connectors never write `.sediment` files. They write **entries** into an
**archive** (`sediment_connector.Archive`). The SDK's `StagingArchive` writes
them to a **staging directory**, specified below as **version 0**, which
Sediment later ingests into the source's `.sediment` file. Ingestion is
implemented in Sediment, not here.

## No personal data

A `.sediment` file is meant to be shared as-is, so **nothing put into an
archive may identify or describe the user**: no account names, cookies,
tokens, credentials, history, likes, subscriptions, IP addresses, local paths
or user configuration. Watch for indirect leaks: signed media URLs often embed
the requester's IP address; dumps contain contributor names; HTTP headers
contain cookies. Prefer allowlists of public fields over denylists. Every
reference connector that writes content has a test proving such data is not
archived.

## The Archive API

```python
class Archive(Protocol):
    def put(
        self,
        key: str,
        data: bytes | BinaryReader,
        *,
        mime: str,
        storage_class: StorageClass | None = None,
        timestamp: datetime | None = None,
        metadata: Mapping[str, JSONValue] | None = None,
    ) -> None: ...
    def delete(self, key: str) -> None: ...
    def commit(self) -> None: ...
```

- **`key`**: a URL (`https://www.youtube.com/watch?v=dQw4w9WgXcQ`) or a title
  (`Albert Einstein`). A non-empty Unicode string, encodable as UTF-8, without
  NUL characters. Compared exactly, with no normalization: the connector
  chooses a canonical form. Putting an existing key replaces the entry. A
  connector may derive extra keys for related content with a URL fragment
  (the YouTube connector uses `#info.json` and `#thumbnail`).
- **`data`**: the content, as `bytes` or as any object with
  `read(size) -> bytes` (an open file, an HTTP response, `io.BytesIO`). Streams
  are read to their end in 1 MiB chunks and never loaded whole into memory by
  `StagingArchive`. The archive does not close the stream.
- **`mime`**: media type of the content, `type/subtype` with optional
  parameters (`text/html; charset=utf-8`).
- **`storage_class`**: one of the three storage classes below. When omitted,
  it is inferred from `mime` by `infer_storage_class`, which mirrors the
  `.sediment` format (sediment repository, `docs/format.md` §6.1):
  `video/*`, `audio/*` → `raw-seekable`; images (except SVG), fonts and
  compressed `application/*` types → `media`; anything else, including
  unknown types → `text`.
- **`timestamp`**: when the content was published or last modified **at the
  source** (not when it was fetched). Must be timezone-aware; stored in UTC.
- **`metadata`**: public, JSON-encodable facts about the entry (title,
  duration, page id...). `NaN` and infinities are rejected. The archive keeps
  its own copy.
- **`delete(key)`**: the entry no longer exists at the source. Deleting an
  unknown key is not an error (the connector cannot know what the `.sediment`
  file already holds).
- **`commit()`**: makes everything written so far durable and visible to
  Sediment. Anything written after the last commit is discarded if the
  connector crashes or fails. Connectors that write a lot commit periodically
  (the Wikipedia connector every 10,000 pages) and always commit at the end.

Invalid arguments raise `ArchiveError` (a `ValueError`) and write nothing.

### Storage classes

| Value | For | Expected storage in `.sediment` |
| --- | --- | --- |
| `text` | HTML, wikitext, JSON metadata | compressed, full-text indexed |
| `media` | images, thumbnails, fonts, archives | stored as-is, read whole |
| `raw-seekable` | video, audio | stored uncompressed, read by byte range |

The exact on-disk treatment is defined by the `.sediment` format in the
sediment repository; connectors only declare the class.

### Implementations

| Class | Use |
| --- | --- |
| `StagingArchive(directory)` | Writes the staging layout below. Context manager; `close()` when done. Reopening an existing staging directory appends to it. |
| `MemoryArchive()` | For tests. `entries` is the current state, `committed` the state as of the last commit (what Sediment would see), `commits` the number of commits. Same validation as `StagingArchive`. |

## Staging layout, version 0

```
<staging directory>/
├── entries.jsonl         append-only log of records, one JSON object per line
└── blobs/
    ├── <sha256 hex>      content of a put, named by the SHA-256 of its bytes
    └── .tmp-<random>     a blob being written (ignore)
```

### `entries.jsonl`

UTF-8, one JSON object per line, each line terminated by `\n`. Writers emit
compact JSON with sorted keys and non-ASCII characters unescaped; readers must
not depend on formatting or key order. Every record has an `op` field.

**Header**: always the first line, written exactly once.

```json
{"format":"sediment-staging","op":"header","version":0}
```

A reader must refuse a log whose first record is not a header with
`format = "sediment-staging"` and a `version` it supports.

**Put**: add or replace an entry.

```json
{"blob":"9f86d081884c7d65...","key":"Albert Einstein","metadata":{"page_id":736},"mime":"text/x-wiki; charset=utf-8","op":"put","size":40,"storage_class":"text","timestamp":"2024-03-14T12:00:00Z"}
```

| Field | Type | Meaning |
| --- | --- | --- |
| `key` | string | Entry key (URL or title). |
| `blob` | string | Lower-case hex SHA-256 of the content: the file `blobs/<blob>`. |
| `size` | integer | Content length in bytes. |
| `mime` | string | Media type, as given by the connector. |
| `storage_class` | string | `text`, `media` or `raw-seekable` (never null: inference already happened). |
| `timestamp` | string or null | RFC 3339 in UTC with a `Z` suffix: `YYYY-MM-DDTHH:MM:SSZ`, or with microseconds `YYYY-MM-DDTHH:MM:SS.ffffffZ`. |
| `metadata` | object or null | Public JSON metadata. |

**Delete**: remove an entry.

```json
{"key":"Old page","op":"delete"}
```

**Commit**: a checkpoint.

```json
{"op":"commit"}
```

### `blobs/`

Each put's content is stored in `blobs/<sha256>`. Identical content is stored
once (content addressing), so several puts may share a blob. A blob being
written is named `.tmp-<random hex>` and renamed atomically once complete;
files whose names start with `.` are never blobs.

### Write order and durability

`StagingArchive` guarantees:

1. A put's blob is fully written and `fsync`ed, then renamed to its final
   name, **before** its put record is appended to the log.
2. On `commit()`, the commit record is appended, then the log, the `blobs/`
   directory and the staging directory are `fsync`ed, before `commit()`
   returns.
3. Records are only ever appended. A crash can leave, after the last commit
   record, uncommitted records and possibly a final line without a trailing
   `\n`, plus orphan `.tmp-*` files or unreferenced blobs.

### Ingestion rules (for Sediment)

To ingest a staging directory, Sediment must:

1. Check the header (first line).
2. Replay records in order **up to and including the last `commit` record**;
   ignore everything after it, including an unterminated final line.
3. For each committed `put`, verify that `blobs/<blob>` exists, has `size`
   bytes and the SHA-256 `blob`; reject the staging directory otherwise.
   Within a replay, a later put or delete of the same key overrides an earlier
   one.
4. Ignore `.tmp-*` files and blobs no committed record references.

What happens to a staging directory after ingestion (deleted, truncated,
reused) is Sediment's decision.

### Outbox (applications)

Applications save through `AppContext.save_job()`, which uses one staging
directory per job inside the app's staging directory:

```
<staging>/
├── work/<job>/      a job being written (Sediment never reads it)
└── outbox/<job>/    a finished job, ready for ingestion
```

- `<job>` is `<20-digit nanosecond timestamp>-<8 hex digits>`, so names sort
  in creation order.
- A job moves from `work/` to `outbox/` with one `rename`, after its archive
  is closed: Sediment only ever sees complete directories.
- Sediment ingests `outbox/` directories in name order and deletes each one
  once its content is durable in the `.sediment` file. Directories left in
  `work/` by a crash are deleted by Sediment before the app starts.

### Versioning

The version only changes when a reader of the previous version would
misinterpret the new layout. Adding a new optional record field does not
change the version; readers ignore unknown fields. A new `op`, a changed
field meaning or a changed blob naming does.
