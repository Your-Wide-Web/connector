"""Save a YouTube video by URL: the video file, its thumbnail and its public metadata.

yt-dlp does the extraction and download into a temporary directory; the files
are then streamed into the archive. One saved video produces three entries:

| Key | Content | Storage class |
| --- | --- | --- |
| `https://www.youtube.com/watch?v=<id>` | the video file | raw-seekable |
| `https://www.youtube.com/watch?v=<id>#info.json` | public metadata (JSON) | text |
| `https://www.youtube.com/watch?v=<id>#thumbnail` | the thumbnail, if any | media |
"""

import json
import re
import tempfile
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from types import TracebackType
from typing import Final, Protocol, Self
from urllib.parse import parse_qs, urlsplit

import yt_dlp

from sediment_connector import ApplicationConnector, Archive, JSONValue, StorageClass

WATCH_URL: Final = "https://www.youtube.com/watch?v={video_id}"
"""Canonical URL of a video, used as its archive key. Drops tracking parameters like `si=`."""

INFO_SUFFIX: Final = "#info.json"
THUMBNAIL_SUFFIX: Final = "#thumbnail"

_VIDEO_ID_RE: Final = re.compile(r"^[A-Za-z0-9_-]{11}$")
_WATCH_HOSTS: Final = frozenset(
    {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"}
)
_PATH_PREFIXES: Final = ("/shorts/", "/embed/", "/live/")

# Allowlist, not a denylist: yt-dlp's info dict also holds signed media URLs
# that embed the requester's IP address, HTTP headers and cookies. Only these
# public facts about the video are kept.
PUBLIC_FIELDS: Final = (
    "id",
    "title",
    "description",
    "channel",
    "channel_id",
    "channel_url",
    "uploader",
    "uploader_id",
    "uploader_url",
    "upload_date",
    "timestamp",
    "duration",
    "language",
    "tags",
    "categories",
    "chapters",
    "width",
    "height",
    "fps",
    "ext",
    "license",
    "age_limit",
    "live_status",
    "view_count",
    "like_count",
)
_CHAPTER_FIELDS: Final = ("start_time", "end_time", "title")

_MIME_TYPES: Final = {
    ".mp4": "video/mp4",
    ".webm": "video/webm",
    ".mkv": "video/x-matroska",
    ".3gp": "video/3gpp",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".png": "image/png",
}


class YoutubeDL(Protocol):
    """The part of `yt_dlp.YoutubeDL` this connector uses. Tests substitute a fake."""

    def __enter__(self) -> Self: ...

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None: ...

    def extract_info(self, url: str, download: bool = True) -> Mapping[str, object] | None:
        """Resolve `url` and, if `download`, download it according to the params."""
        ...


type YoutubeDLFactory = Callable[[dict[str, object]], YoutubeDL]


def real_youtube_dl(params: dict[str, object]) -> YoutubeDL:
    """Create a real yt-dlp downloader."""
    downloader: YoutubeDL = yt_dlp.YoutubeDL(params)
    return downloader


def video_id(url: str) -> str | None:
    """The 11-character video id of a YouTube video URL, or `None` if it is not one."""
    parts = urlsplit(url.strip())
    if parts.scheme not in {"http", "https"}:
        return None
    host = (parts.hostname or "").lower()
    candidate: str | None = None
    if host == "youtu.be":
        candidate = parts.path.strip("/").split("/")[0]
    elif host in _WATCH_HOSTS:
        if parts.path == "/watch":
            candidate = parse_qs(parts.query).get("v", [""])[0]
        elif parts.path.startswith(_PATH_PREFIXES):
            candidate = parts.path.split("/")[2]
    if candidate and _VIDEO_ID_RE.match(candidate):
        return candidate
    return None


def download_params(workdir: Path) -> dict[str, object]:
    """yt-dlp options: one file with audio and video, plus the thumbnail, into `workdir`."""
    return {
        # Best single file that already contains audio and video, so no ffmpeg
        # merge is needed inside the microVM.
        "format": "b",
        "outtmpl": {"default": str(workdir / "%(id)s.%(ext)s")},
        "writethumbnail": True,
        "noplaylist": True,
        # yt-dlp's cache lives in the user's home by default; keep nothing.
        "cachedir": False,
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
    }


def public_metadata(info: Mapping[str, object], canonical_url: str) -> dict[str, JSONValue]:
    """The allowlisted public facts of a yt-dlp info dict. See `PUBLIC_FIELDS`."""
    metadata: dict[str, JSONValue] = {"webpage_url": canonical_url}
    for field in PUBLIC_FIELDS:
        value = info.get(field)
        if field == "chapters":
            chapters = _chapters(value)
            if chapters:
                metadata[field] = chapters
        elif isinstance(value, str | int | float | bool):
            metadata[field] = value
        elif isinstance(value, list) and all(isinstance(item, str) for item in value):
            metadata[field] = list(value)
    return metadata


def published_at(info: Mapping[str, object]) -> datetime | None:
    """Publication time from `timestamp` (epoch seconds), else `upload_date` (YYYYMMDD)."""
    timestamp = info.get("timestamp")
    if isinstance(timestamp, int | float) and not isinstance(timestamp, bool):
        return datetime.fromtimestamp(timestamp, UTC)
    upload_date = info.get("upload_date")
    if isinstance(upload_date, str) and re.fullmatch(r"\d{8}", upload_date):
        return datetime.strptime(upload_date, "%Y%m%d").replace(tzinfo=UTC)
    return None


class YouTubeConnector(ApplicationConnector):
    """Saves YouTube videos by URL."""

    def __init__(self, youtube_dl: YoutubeDLFactory = real_youtube_dl) -> None:
        self._youtube_dl = youtube_dl

    def accepts(self, url: str) -> bool:
        """Whether `url` is a YouTube video URL (watch, youtu.be, shorts, embed, live)."""
        return video_id(url) is not None

    def save_item(self, url: str, archive: Archive) -> None:
        """Download the video at `url` and put the video, metadata and thumbnail, then commit."""
        found = video_id(url)
        if found is None:
            raise ValueError(f"not a YouTube video URL: {url!r}")
        canonical = WATCH_URL.format(video_id=found)

        with tempfile.TemporaryDirectory(prefix="sediment-youtube-") as tmp:
            with self._youtube_dl(download_params(Path(tmp))) as downloader:
                info = downloader.extract_info(canonical, download=True)
            if not info:
                raise RuntimeError(f"yt-dlp returned no information for {canonical}")

            video = _downloaded_file(info)
            thumbnail = _thumbnail_file(info)
            timestamp = published_at(info)
            info_key = canonical + INFO_SUFFIX
            thumbnail_key = canonical + THUMBNAIL_SUFFIX if thumbnail else None

            metadata = public_metadata(info, canonical)
            archive.put(
                info_key,
                json.dumps(metadata, ensure_ascii=False, indent=2).encode("utf-8"),
                mime="application/json",
                storage_class=StorageClass.TEXT,
                timestamp=timestamp,
            )
            if thumbnail is not None and thumbnail_key is not None:
                with thumbnail.open("rb") as stream:
                    archive.put(
                        thumbnail_key,
                        stream,
                        mime=_mime_type(thumbnail),
                        storage_class=StorageClass.MEDIA,
                        timestamp=timestamp,
                    )
            with video.open("rb") as stream:
                archive.put(
                    canonical,
                    stream,
                    mime=_mime_type(video),
                    storage_class=StorageClass.RAW_SEEKABLE,
                    timestamp=timestamp,
                    metadata={
                        "title": metadata.get("title"),
                        "info": info_key,
                        "thumbnail": thumbnail_key,
                    },
                )
        archive.commit()


def _downloaded_file(info: Mapping[str, object]) -> Path:
    downloads = info.get("requested_downloads")
    if isinstance(downloads, list) and downloads and isinstance(downloads[0], Mapping):
        path = downloads[0].get("filepath")
        if isinstance(path, str) and Path(path).is_file():
            return Path(path)
    raise RuntimeError("yt-dlp did not report a downloaded video file")


def _thumbnail_file(info: Mapping[str, object]) -> Path | None:
    # With `writethumbnail`, yt-dlp writes the best thumbnail and records its path.
    thumbnails = info.get("thumbnails")
    if not isinstance(thumbnails, list):
        return None
    for thumbnail in reversed(thumbnails):
        if isinstance(thumbnail, Mapping):
            path = thumbnail.get("filepath")
            if isinstance(path, str) and Path(path).is_file():
                return Path(path)
    return None


def _chapters(value: object) -> list[JSONValue]:
    if not isinstance(value, list):
        return []
    chapters: list[JSONValue] = []
    for chapter in value:
        if isinstance(chapter, Mapping):
            chapters.append(
                {
                    field: chapter[field]
                    for field in _CHAPTER_FIELDS
                    if isinstance(chapter.get(field), str | int | float)
                }
            )
    return chapters


def _mime_type(path: Path) -> str:
    return _MIME_TYPES.get(path.suffix.lower(), "application/octet-stream")
