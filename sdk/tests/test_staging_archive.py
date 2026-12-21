import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from sediment_connector import Archive, ArchiveError, StagingArchive, StorageClass
from sediment_connector.archive import BinaryReader


def records(directory: Path) -> list[dict[str, object]]:
    lines = (directory / "entries.jsonl").read_text("utf-8").splitlines()
    return [json.loads(line) for line in lines]


class CountingStream:
    """A stream that produces `size` bytes and remembers the largest read requested."""

    def __init__(self, size: int) -> None:
        self.remaining = size
        self.largest_read = 0

    def read(self, size: int = -1, /) -> bytes:
        self.largest_read = max(self.largest_read, size)
        if size < 0:
            raise AssertionError("the archive must read in chunks, never everything at once")
        chunk = min(size, self.remaining)
        self.remaining -= chunk
        return b"\x00" * chunk


def test_new_staging_directory_starts_with_a_header(tmp_path: Path) -> None:
    with StagingArchive(tmp_path / "stage"):
        pass

    assert records(tmp_path / "stage") == [
        {"op": "header", "format": "sediment-staging", "version": 0}
    ]


def test_writes_put_delete_and_commit_records(tmp_path: Path) -> None:
    stage = tmp_path / "stage"
    with StagingArchive(stage) as archive:
        archive.put(
            "Été",
            b"Saison chaude",
            mime="text/x-wiki",
            timestamp=datetime(2024, 6, 21, tzinfo=UTC),
            metadata={"page_id": 42},
        )
        archive.delete("Old page")
        archive.commit()

    digest = hashlib.sha256(b"Saison chaude").hexdigest()
    assert records(stage)[1:] == [
        {
            "op": "put",
            "key": "Été",
            "blob": digest,
            "size": 13,
            "mime": "text/x-wiki",
            "storage_class": "text",
            "timestamp": "2024-06-21T00:00:00Z",
            "metadata": {"page_id": 42},
        },
        {"op": "delete", "key": "Old page"},
        {"op": "commit"},
    ]
    assert (stage / "blobs" / digest).read_bytes() == b"Saison chaude"


def test_log_is_utf8_and_one_record_per_line(tmp_path: Path) -> None:
    stage = tmp_path / "stage"
    with StagingArchive(stage) as archive:
        archive.put("line\nbreak 日本", b"", mime="text/plain")

    raw = (stage / "entries.jsonl").read_bytes()
    assert "日本".encode() in raw
    assert raw.count(b"\n") == 2


def test_streams_large_content_in_chunks(tmp_path: Path) -> None:
    stream = CountingStream(5 * 1024 * 1024 + 7)
    stage = tmp_path / "stage"

    with StagingArchive(stage) as archive:
        archive.put("video", stream, mime="video/mp4")

    put = records(stage)[1]
    assert put["size"] == 5 * 1024 * 1024 + 7
    assert put["storage_class"] == StorageClass.RAW_SEEKABLE.value
    assert stream.largest_read == 1024 * 1024
    assert (stage / "blobs" / str(put["blob"])).stat().st_size == 5 * 1024 * 1024 + 7


def test_identical_content_is_stored_once(tmp_path: Path) -> None:
    stage = tmp_path / "stage"
    with StagingArchive(stage) as archive:
        archive.put("a", b"same", mime="text/plain")
        archive.put("b", b"same", mime="text/plain")

    assert [path.name for path in (stage / "blobs").iterdir()] == [
        hashlib.sha256(b"same").hexdigest()
    ]


def test_failed_stream_leaves_no_blob_and_no_record(tmp_path: Path) -> None:
    class BrokenStream:
        def read(self, size: int = -1, /) -> bytes:
            raise OSError("connection reset")

    stream: BinaryReader = BrokenStream()
    stage = tmp_path / "stage"
    with StagingArchive(stage) as archive, pytest.raises(OSError, match="connection reset"):
        archive.put("a", stream, mime="text/plain")

    assert list((stage / "blobs").iterdir()) == []
    assert len(records(stage)) == 1


def test_invalid_put_writes_nothing(tmp_path: Path) -> None:
    stage = tmp_path / "stage"
    with StagingArchive(stage) as archive, pytest.raises(ArchiveError):
        archive.put("a", b"data", mime="not a mime")

    assert list((stage / "blobs").iterdir()) == []
    assert len(records(stage)) == 1


def test_reopening_appends_without_a_second_header(tmp_path: Path) -> None:
    stage = tmp_path / "stage"
    with StagingArchive(stage) as archive:
        archive.put("a", b"1", mime="text/plain")
        archive.commit()
    with StagingArchive(stage) as archive:
        archive.delete("a")
        archive.commit()

    assert [record["op"] for record in records(stage)] == [
        "header",
        "put",
        "commit",
        "delete",
        "commit",
    ]


def test_refuses_a_directory_with_an_unknown_header(tmp_path: Path) -> None:
    stage = tmp_path / "stage"
    stage.mkdir()
    (stage / "entries.jsonl").write_text(
        '{"op":"header","format":"sediment-staging","version":9}\n'
    )

    with pytest.raises(ArchiveError, match="unsupported staging header"):
        StagingArchive(stage)


def test_operations_after_close_fail(tmp_path: Path) -> None:
    archive = StagingArchive(tmp_path / "stage")
    archive.close()

    with pytest.raises(ArchiveError, match="closed"):
        archive.put("a", b"", mime="text/plain")
    with pytest.raises(ArchiveError, match="closed"):
        archive.commit()


def test_implements_the_archive_protocol(tmp_path: Path) -> None:
    # Checked by mypy: assigning to an `Archive` fails if a method drifts.
    with StagingArchive(tmp_path / "stage") as staging:
        archive: Archive = staging
        archive.commit()
