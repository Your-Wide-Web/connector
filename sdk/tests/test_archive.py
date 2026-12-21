import io
from datetime import UTC, datetime, timedelta, timezone

import pytest

from sediment_connector import ArchiveError, MemoryArchive, StorageClass, infer_storage_class


@pytest.mark.parametrize(
    ("mime", "expected"),
    [
        ("text/html; charset=utf-8", StorageClass.TEXT),
        ("text/x-wiki", StorageClass.TEXT),
        ("application/json", StorageClass.TEXT),
        ("application/ld+json", StorageClass.TEXT),
        ("image/svg+xml", StorageClass.TEXT),
        ("video/mp4", StorageClass.RAW_SEEKABLE),
        ("image/jpeg", StorageClass.MEDIA),
        ("audio/ogg", StorageClass.RAW_SEEKABLE),
        ("font/woff2", StorageClass.MEDIA),
        ("application/zip", StorageClass.MEDIA),
        ("application/x-unknown", StorageClass.TEXT),
        ("application/octet-stream", StorageClass.MEDIA),
    ],
)
def test_infers_storage_class_from_mime(mime: str, expected: StorageClass) -> None:
    assert infer_storage_class(mime) is expected


def test_memory_archive_stores_bytes_and_streams() -> None:
    archive = MemoryArchive()

    archive.put("a", b"hello", mime="text/plain")
    archive.put("b", io.BytesIO(b"x" * 3_000_000), mime="video/mp4")

    assert archive.entries["a"].data == b"hello"
    assert archive.entries["a"].storage_class is StorageClass.TEXT
    assert len(archive.entries["b"].data) == 3_000_000
    assert archive.entries["b"].storage_class is StorageClass.RAW_SEEKABLE


def test_explicit_storage_class_overrides_inference() -> None:
    archive = MemoryArchive()

    archive.put("a", b"{}", mime="application/json", storage_class=StorageClass.MEDIA)

    assert archive.entries["a"].storage_class is StorageClass.MEDIA


def test_only_committed_entries_are_visible() -> None:
    archive = MemoryArchive()
    archive.put("kept", b"1", mime="text/plain")
    archive.commit()

    archive.put("pending", b"2", mime="text/plain")
    archive.delete("kept")

    assert set(archive.committed) == {"kept"}
    assert set(archive.entries) == {"pending"}
    assert archive.commits == 1


def test_put_replaces_and_delete_ignores_unknown_keys() -> None:
    archive = MemoryArchive()
    archive.put("a", b"1", mime="text/plain")
    archive.put("a", b"2", mime="text/plain")
    archive.delete("never-existed")

    assert archive.entries["a"].data == b"2"


def test_timestamps_are_normalized_to_utc() -> None:
    archive = MemoryArchive()
    paris = timezone(timedelta(hours=1))

    archive.put("a", b"", mime="text/plain", timestamp=datetime(2024, 1, 1, 13, 0, tzinfo=paris))
    archive.put("b", b"", mime="text/plain", timestamp=datetime(2024, 1, 1, 12, 0, 0, 5, UTC))

    assert archive.entries["a"].timestamp == "2024-01-01T12:00:00Z"
    assert archive.entries["b"].timestamp == "2024-01-01T12:00:00.000005Z"


def test_metadata_is_copied() -> None:
    archive = MemoryArchive()
    tags = ["a"]

    archive.put("a", b"", mime="text/plain", metadata={"tags": tags})
    tags.append("b")

    assert archive.entries["a"].metadata == {"tags": ["a"]}


@pytest.mark.parametrize("key", ["", "nul\x00byte", "\udcff"])
def test_rejects_invalid_keys(key: str) -> None:
    with pytest.raises(ArchiveError, match="key"):
        MemoryArchive().put(key, b"", mime="text/plain")


def test_accepts_unicode_url_and_title_keys() -> None:
    archive = MemoryArchive()

    archive.put("Zürich", b"", mime="text/plain")
    archive.put("https://fr.wikipedia.org/wiki/Été", b"", mime="text/plain")

    assert set(archive.entries) == {"Zürich", "https://fr.wikipedia.org/wiki/Été"}


@pytest.mark.parametrize("mime", ["", "text", "text/", "/html", "text html"])
def test_rejects_invalid_mime(mime: str) -> None:
    with pytest.raises(ArchiveError, match="mime"):
        MemoryArchive().put("a", b"", mime=mime)


def test_rejects_naive_timestamps() -> None:
    with pytest.raises(ArchiveError, match="timezone-aware"):
        MemoryArchive().put("a", b"", mime="text/plain", timestamp=datetime(2024, 1, 1))


@pytest.mark.parametrize("metadata", [{"value": object()}, {"value": float("nan")}])
def test_rejects_metadata_that_is_not_json(metadata: dict[str, object]) -> None:
    with pytest.raises(ArchiveError, match="JSON"):
        MemoryArchive().put("a", b"", mime="text/plain", metadata=metadata)  # type: ignore[arg-type]
