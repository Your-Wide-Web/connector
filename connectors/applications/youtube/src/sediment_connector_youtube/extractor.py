"""Everything that goes through yt-dlp: search, video details, playable streams, downloads.

yt-dlp is reached through a factory (`YoutubeDLFactory`) so tests can pass a
fake and never touch the network.
"""

import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from types import TracebackType
from typing import Final, Protocol, Self
from urllib.parse import parse_qs, urlsplit

import yt_dlp

from sediment_connector import JSONValue
from sediment_connector_youtube.ids import is_video_id, watch_url
from sediment_connector_youtube.metadata import public_metadata

SEARCH_LIMIT: Final = 24
"""Results returned by one search."""

STREAM_FORMAT: Final = "18/b[vcodec!=none][acodec!=none][protocol^=http]"
"""Format played live: a single progressive MP4 file (audio and video together),
which any browser plays with range requests. Format 18 is 360p H.264/AAC."""

SAVE_FORMAT_WITH_FFMPEG: Final = (
    "bv*[height<=1080][vcodec^=avc1]+ba[ext=m4a]/b[height<=1080][ext=mp4]/b[ext=mp4]/b"
)
"""Format saved when ffmpeg can merge separate video and audio streams: up to
1080p H.264 with AAC audio, in MP4, so every browser plays it."""

SAVE_FORMAT_WITHOUT_FFMPEG: Final = "b[ext=mp4]/b"
"""Format saved without ffmpeg: the best single file that has audio and video."""

STREAM_URL_LIFETIME: Final = 3600.0
"""Seconds a resolved stream URL is reused when it does not say when it expires."""


class YoutubeDL(Protocol):
    """The part of `yt_dlp.YoutubeDL` used here. Tests substitute a fake."""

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
    """Create a real yt-dlp instance."""
    downloader: YoutubeDL = yt_dlp.YoutubeDL(params)
    return downloader


def yt_dlp_version() -> str:
    """Version of the yt-dlp package in use."""
    return str(yt_dlp.version.__version__)


def _base_params() -> dict[str, object]:
    return {
        # yt-dlp's cache lives in the user's home by default; keep nothing.
        "cachedir": False,
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "noplaylist": True,
    }


def search_params() -> dict[str, object]:
    """Options for a search: list results without resolving each video."""
    return {**_base_params(), "extract_flat": "in_playlist", "skip_download": True}


def details_params() -> dict[str, object]:
    """Options to read a video's details without downloading it."""
    return {**_base_params(), "skip_download": True}


def stream_params() -> dict[str, object]:
    """Options to resolve the live stream URL of a video."""
    return {**_base_params(), "skip_download": True, "format": STREAM_FORMAT}


def download_params(workdir: Path, *, ffmpeg: bool) -> dict[str, object]:
    """Options to download a video and its thumbnail into `workdir`."""
    params: dict[str, object] = {
        **_base_params(),
        "format": SAVE_FORMAT_WITH_FFMPEG if ffmpeg else SAVE_FORMAT_WITHOUT_FFMPEG,
        "outtmpl": {"default": str(workdir / "%(id)s.%(ext)s")},
        "writethumbnail": True,
    }
    if ffmpeg:
        params["merge_output_format"] = "mp4"
    return params


@dataclass(frozen=True)
class SearchResult:
    """One video in search results. Public facts only."""

    id: str
    title: str
    channel: str | None
    duration: float | None
    view_count: int | None

    def to_json(self) -> dict[str, JSONValue]:
        """JSON shape returned by the API."""
        return {
            "id": self.id,
            "title": self.title,
            "channel": self.channel,
            "duration": self.duration,
            "view_count": self.view_count,
        }


@dataclass(frozen=True)
class Stream:
    """A resolved, directly fetchable media URL. Never sent to the browser."""

    url: str
    headers: Mapping[str, str]
    expires_at: float


def search(factory: YoutubeDLFactory, query: str, limit: int = SEARCH_LIMIT) -> list[SearchResult]:
    """Search YouTube for videos matching `query`."""
    with factory(search_params()) as downloader:
        info = downloader.extract_info(f"ytsearch{limit}:{query}", download=False)
    results: list[SearchResult] = []
    for entry in _entries(info):
        video = entry.get("id")
        title = entry.get("title")
        if not isinstance(video, str) or not is_video_id(video) or not isinstance(title, str):
            continue
        results.append(
            SearchResult(
                id=video,
                title=title,
                channel=_optional_str(entry.get("channel") or entry.get("uploader")),
                duration=_optional_number(entry.get("duration")),
                view_count=_optional_int(entry.get("view_count")),
            )
        )
    return results


def details(factory: YoutubeDLFactory, video: str) -> dict[str, JSONValue]:
    """Public details of a video, for its watch page."""
    url = watch_url(video)
    with factory(details_params()) as downloader:
        info = downloader.extract_info(url, download=False)
    if not info:
        raise LookupError(f"no information for {url}")
    return public_metadata(info, url)


def resolve_stream(factory: YoutubeDLFactory, video: str, now: float | None = None) -> Stream:
    """The progressive stream to play `video` live. See `STREAM_FORMAT`."""
    with factory(stream_params()) as downloader:
        info = downloader.extract_info(watch_url(video), download=False)
    if not info:
        raise LookupError(f"no stream for {video}")
    url = info.get("url")
    if not isinstance(url, str) or not url.startswith("https://"):
        raise LookupError(f"no progressive stream for {video}")
    raw_headers = info.get("http_headers")
    headers = (
        {str(k): str(v) for k, v in raw_headers.items()} if isinstance(raw_headers, Mapping) else {}
    )
    return Stream(url=url, headers=headers, expires_at=_expiry(url, now or time.time()))


def _expiry(url: str, now: float) -> float:
    expire = parse_qs(urlsplit(url).query).get("expire", [""])[0]
    if expire.isdigit():
        # Renew a little before the URL actually expires.
        return min(float(expire) - 60, now + STREAM_URL_LIFETIME)
    return now + STREAM_URL_LIFETIME


def _entries(info: Mapping[str, object] | None) -> list[Mapping[str, object]]:
    if not info:
        return []
    entries = info.get("entries")
    if not isinstance(entries, list):
        return []
    return [entry for entry in entries if isinstance(entry, Mapping)]


def _optional_str(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _optional_number(value: object) -> float | None:
    if isinstance(value, int | float) and not isinstance(value, bool):
        return float(value)
    return None


def _optional_int(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None
