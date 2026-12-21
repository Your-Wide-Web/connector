"""The save system: how a connector writes content for Sediment.

A connector never writes a `.sediment` file itself. It writes entries into an
`Archive`; Sediment later ingests them into the source's `.sediment` file.

**No personal data, ever.** A `.sediment` file is meant to be shared as-is, so
nothing put into an archive may identify or describe the user: no account
names, cookies, tokens, history, likes, subscriptions, IP addresses (beware of
signed media URLs that embed one), local paths or user configuration. Only the
public content of the source and its public metadata. Application user data
lives in the application's own database, never in an archive.

The on-disk layout written by `StagingArchive` is specified in docs/archive.md.
"""

import hashlib
import json
import os
import re
import uuid
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from types import TracebackType
from typing import IO, Final, Protocol, Self

from sediment_connector.kinds import StorageClass

type JSONValue = None | bool | int | float | str | Sequence[JSONValue] | Mapping[str, JSONValue]
"""A value `json.dumps` can encode: None, booleans, numbers, strings, lists and dicts of these."""

STAGING_FORMAT: Final = "sediment-staging"
"""Value of the `format` field of the staging header record."""

STAGING_VERSION: Final = 0
"""Version of the staging layout written by `StagingArchive` (see docs/archive.md)."""

_CHUNK_SIZE: Final = 1024 * 1024
_MIME_RE: Final = re.compile(
    r"^[A-Za-z0-9][A-Za-z0-9!#$&^_.+-]*/[A-Za-z0-9][A-Za-z0-9!#$&^_.+-]*(\s*;.*)?$"
)
# Must match `is_compressed_application` in sediment-format (docs/format.md §6.1).
_COMPRESSED_APPLICATION_SUBTYPES: Final = frozenset(
    {
        "zip",
        "gzip",
        "x-gzip",
        "zstd",
        "x-xz",
        "x-bzip2",
        "x-7z-compressed",
        "pdf",
        "octet-stream",
        "wasm",
        "x-sediment",
    }
)


class BinaryReader(Protocol):
    """Anything with a `read(size)` returning bytes: open files, HTTP responses, `io.BytesIO`."""

    def read(self, size: int = -1, /) -> bytes:
        """Read at most `size` bytes; an empty result means end of stream."""
        ...


class ArchiveError(ValueError):
    """An archive operation was given invalid arguments or used after `close()`."""


class Archive(Protocol):
    """Where a connector saves content. Implemented by Sediment, `StagingArchive`, `MemoryArchive`.

    Every entry is identified by a key: a URL (`https://www.youtube.com/watch?v=...`)
    or a title (`Albert Einstein`). Keys are non-empty Unicode strings, compared
    exactly (no normalization). Putting an existing key replaces the entry.

    Nothing written becomes visible to Sediment until `commit()`: a crash or an
    error discards everything since the last commit. Connectors that write a
    lot (a wiki dump) should commit periodically.

    Never put personal data into an archive (see the module documentation):
    the resulting `.sediment` file is meant to be shareable as-is.
    """

    def put(
        self,
        key: str,
        data: bytes | BinaryReader,
        *,
        mime: str,
        storage_class: StorageClass | None = None,
        timestamp: datetime | None = None,
        metadata: Mapping[str, JSONValue] | None = None,
    ) -> None:
        """Add or replace an entry.

        Args:
            key: URL or title identifying the entry.
            data: The content, either as bytes or as a stream read to its end
                in chunks (large files are never loaded whole in memory). The
                archive does not close the stream.
            mime: Media type of the content, e.g. `text/html; charset=utf-8`.
            storage_class: How to store it. Defaults to `infer_storage_class(mime)`.
            timestamp: When the content was published or last modified at the
                source (timezone-aware). Not when it was fetched.
            metadata: Public, JSON-encodable facts about the entry (title,
                duration, language...). No personal data.

        Raises:
            ArchiveError: On an invalid argument.
        """
        ...

    def delete(self, key: str) -> None:
        """Remove an entry, e.g. a page deleted at the source. Unknown keys are not an error."""
        ...

    def commit(self) -> None:
        """Make everything written so far durable and visible to Sediment."""
        ...


def infer_storage_class(mime: str) -> StorageClass:
    """Default storage class for a media type.

    Mirrors `StorageClass::for_mime` in the sediment repository
    (docs/format.md §6.1); keep both in sync. Video and audio are seekable,
    already-compressed binaries (images, fonts, archives) are media, and
    everything else, including unknown types, is text: the format falls back
    to storing incompressible text blocks as-is.
    """
    essence = mime.split(";", 1)[0].strip().lower()
    top, _, sub = essence.partition("/")
    if top in ("video", "audio"):
        return StorageClass.RAW_SEEKABLE
    if (top == "image" and sub != "svg+xml") or top == "font":
        return StorageClass.MEDIA
    if top == "application" and (sub in _COMPRESSED_APPLICATION_SUBTYPES or sub.startswith("vnd.")):
        return StorageClass.MEDIA
    return StorageClass.TEXT


@dataclass(frozen=True)
class _CheckedPut:
    """Validated and normalized arguments of `Archive.put`."""

    storage_class: StorageClass
    timestamp: str | None
    metadata: dict[str, JSONValue] | None


def _check_key(key: object) -> str:
    if not isinstance(key, str) or not key:
        raise ArchiveError(f"key must be a non-empty string, got {key!r}")
    if "\x00" in key:
        raise ArchiveError(f"key must not contain NUL characters: {key!r}")
    try:
        key.encode("utf-8")
    except UnicodeEncodeError as error:
        raise ArchiveError(f"key is not encodable as UTF-8: {key!r}") from error
    return key


def _check_put(
    key: str,
    mime: str,
    storage_class: StorageClass | None,
    timestamp: datetime | None,
    metadata: Mapping[str, JSONValue] | None,
) -> _CheckedPut:
    _check_key(key)
    if not isinstance(mime, str) or not _MIME_RE.match(mime):
        raise ArchiveError(f"{key!r}: mime must look like 'type/subtype', got {mime!r}")
    if storage_class is not None and not isinstance(storage_class, StorageClass):
        raise ArchiveError(f"{key!r}: storage_class must be a StorageClass, got {storage_class!r}")

    formatted_timestamp = None
    if timestamp is not None:
        if timestamp.tzinfo is None or timestamp.utcoffset() is None:
            raise ArchiveError(f"{key!r}: timestamp must be timezone-aware, got {timestamp!r}")
        formatted_timestamp = timestamp.astimezone(UTC).isoformat().replace("+00:00", "Z")

    checked_metadata = None
    if metadata is not None:
        try:
            # Round-trip through JSON: rejects anything not encodable and
            # detaches the stored copy from the caller's objects.
            checked_metadata = json.loads(json.dumps(dict(metadata), allow_nan=False))
        except (TypeError, ValueError) as error:
            raise ArchiveError(f"{key!r}: metadata is not JSON-encodable: {error}") from error

    return _CheckedPut(
        storage_class=storage_class or infer_storage_class(mime),
        timestamp=formatted_timestamp,
        metadata=checked_metadata,
    )


def _iter_chunks(data: bytes | BinaryReader) -> Iterator[bytes]:
    if isinstance(data, bytes):
        yield data
        return
    while chunk := data.read(_CHUNK_SIZE):
        yield chunk


@dataclass(frozen=True)
class MemoryEntry:
    """An entry held by `MemoryArchive`."""

    data: bytes
    mime: str
    storage_class: StorageClass
    timestamp: str | None
    """RFC 3339 UTC timestamp, as written in the staging log."""
    metadata: dict[str, JSONValue] | None


@dataclass
class MemoryArchive:
    """An in-memory `Archive` for tests. Same validation as `StagingArchive`.

    `entries` is the current state including uncommitted changes; `committed`
    is the state as of the last `commit()`, i.e. what Sediment would see.
    """

    entries: dict[str, MemoryEntry] = field(default_factory=dict)
    committed: dict[str, MemoryEntry] = field(default_factory=dict)
    commits: int = 0

    def put(
        self,
        key: str,
        data: bytes | BinaryReader,
        *,
        mime: str,
        storage_class: StorageClass | None = None,
        timestamp: datetime | None = None,
        metadata: Mapping[str, JSONValue] | None = None,
    ) -> None:
        """See `Archive.put`."""
        checked = _check_put(key, mime, storage_class, timestamp, metadata)
        self.entries[key] = MemoryEntry(
            data=b"".join(_iter_chunks(data)),
            mime=mime,
            storage_class=checked.storage_class,
            timestamp=checked.timestamp,
            metadata=checked.metadata,
        )

    def delete(self, key: str) -> None:
        """See `Archive.delete`."""
        self.entries.pop(_check_key(key), None)

    def commit(self) -> None:
        """See `Archive.commit`."""
        self.committed = dict(self.entries)
        self.commits += 1


class StagingArchive:
    """An `Archive` that writes a staging directory for Sediment to ingest.

    Layout (version 0, specified in docs/archive.md)::

        <directory>/entries.jsonl   append-only log: header, put, delete, commit records
        <directory>/blobs/<sha256>  content of each put, named by its SHA-256 (hex)

    Content is streamed to disk in 1 MiB chunks. Opening an existing staging
    directory appends to it. Use it as a context manager, or call `close()`.
    """

    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self.blobs = directory / "blobs"
        self.blobs.mkdir(parents=True, exist_ok=True)
        log_path = directory / "entries.jsonl"
        is_new = not log_path.exists() or log_path.stat().st_size == 0
        if not is_new:
            _check_header(log_path)
        self._log: IO[bytes] | None = log_path.open("ab")
        if is_new:
            self._append({"op": "header", "format": STAGING_FORMAT, "version": STAGING_VERSION})
            self._sync()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()

    def put(
        self,
        key: str,
        data: bytes | BinaryReader,
        *,
        mime: str,
        storage_class: StorageClass | None = None,
        timestamp: datetime | None = None,
        metadata: Mapping[str, JSONValue] | None = None,
    ) -> None:
        """See `Archive.put`. The blob is written and synced before the record is logged."""
        checked = _check_put(key, mime, storage_class, timestamp, metadata)
        self._open_log()
        digest, size = self._write_blob(data)
        self._append(
            {
                "op": "put",
                "key": key,
                "blob": digest,
                "size": size,
                "mime": mime,
                "storage_class": checked.storage_class.value,
                "timestamp": checked.timestamp,
                "metadata": checked.metadata,
            }
        )

    def delete(self, key: str) -> None:
        """See `Archive.delete`."""
        _check_key(key)
        self._append({"op": "delete", "key": key})

    def commit(self) -> None:
        """See `Archive.commit`. Returns once the log and blobs are synced to disk."""
        self._append({"op": "commit"})
        self._sync()

    def close(self) -> None:
        """Close the log. Uncommitted records stay in the log and are ignored by Sediment."""
        if self._log is not None:
            self._log.close()
            self._log = None

    def _open_log(self) -> IO[bytes]:
        if self._log is None:
            raise ArchiveError(f"staging archive {self.directory} is closed")
        return self._log

    def _append(self, record: dict[str, JSONValue]) -> None:
        line = json.dumps(record, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
        self._open_log().write(line.encode("utf-8") + b"\n")

    def _sync(self) -> None:
        log = self._open_log()
        log.flush()
        os.fsync(log.fileno())
        _fsync_directory(self.blobs)
        _fsync_directory(self.directory)

    def _write_blob(self, data: bytes | BinaryReader) -> tuple[str, int]:
        # Temporary names start with "." so they can never be mistaken for a blob.
        temporary = self.blobs / f".tmp-{uuid.uuid4().hex}"
        hasher = hashlib.sha256()
        size = 0
        try:
            with temporary.open("wb") as blob:
                for chunk in _iter_chunks(data):
                    hasher.update(chunk)
                    blob.write(chunk)
                    size += len(chunk)
                blob.flush()
                os.fsync(blob.fileno())
            digest = hasher.hexdigest()
            # Same content, same name: an existing blob is identical, keep it.
            os.replace(temporary, self.blobs / digest)
        finally:
            temporary.unlink(missing_ok=True)
        return digest, size


def _check_header(log_path: Path) -> None:
    with log_path.open("rb") as log:
        first_line = log.readline()
    try:
        header = json.loads(first_line)
    except ValueError as error:
        raise ArchiveError(f"{log_path}: first line is not a JSON header record") from error
    expected = {"op": "header", "format": STAGING_FORMAT, "version": STAGING_VERSION}
    if header != expected:
        raise ArchiveError(f"{log_path}: unsupported staging header {header!r}")


def _fsync_directory(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
