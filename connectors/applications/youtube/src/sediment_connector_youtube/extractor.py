"""Everything that goes through yt-dlp: playable streams, captions, downloads.

Search and video details come from the website (`web.py`, `pages.py`) and fall
back to yt-dlp when the website cannot be read.

yt-dlp is reached through a factory (`YoutubeDLFactory`) so tests can pass a
fake and never touch the network.
"""

import re
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from types import TracebackType
from typing import Final, Protocol, Self
from urllib.parse import parse_qs, urlsplit

import yt_dlp

from sediment_connector import JSONValue
from sediment_connector_youtube.ids import watch_url
from sediment_connector_youtube.metadata import public_metadata

SAVE_FORMAT_WITH_FFMPEG: Final = (
    "bv*[height<=1080][vcodec^=avc1]+ba[ext=m4a]/b[height<=1080][ext=mp4]/b[ext=mp4]/b"
)
"""Format saved when ffmpeg can merge separate video and audio streams: up to
1080p H.264 with AAC audio, in MP4, so every browser plays it."""

SAVE_FORMAT_WITHOUT_FFMPEG: Final = "b[ext=mp4]/b"
"""Format saved without ffmpeg: the best single file that has audio and video."""

_FORMAT_ID_RE: Final = re.compile(r"^\d+(-\d+)?$")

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


def _base_params(cache_dir: Path | None = None) -> dict[str, object]:
    return {
        # yt-dlp caches YouTube's player code and solved challenges (nothing
        # about the user) in the user's home by default: use the app's data
        # directory instead, or nothing.
        "cachedir": str(cache_dir) if cache_dir else False,
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "noplaylist": True,
    }


def details_params() -> dict[str, object]:
    """Options to read a video's details without downloading it."""
    return {**_base_params(), "skip_download": True}


def media_params(cache_dir: Path | None = None) -> dict[str, object]:
    """Options to list every stream and caption track of a video.

    HLS manifests are skipped: the player uses the DASH streams, and fetching
    the manifest costs a round trip.
    """
    return {
        **_base_params(cache_dir),
        "skip_download": True,
        "extractor_args": {"youtube": {"skip": ["hls"]}},
    }


def download_params(
    workdir: Path, *, ffmpeg: bool, cache_dir: Path | None = None
) -> dict[str, object]:
    """Options to download a video and its thumbnail into `workdir`."""
    params: dict[str, object] = {
        **_base_params(cache_dir),
        "format": SAVE_FORMAT_WITH_FFMPEG if ffmpeg else SAVE_FORMAT_WITHOUT_FFMPEG,
        "outtmpl": {"default": str(workdir / "%(id)s.%(ext)s")},
        "writethumbnail": True,
    }
    if ffmpeg:
        params["merge_output_format"] = "mp4"
    return params


@dataclass(frozen=True)
class Stream:
    """A resolved, directly fetchable media URL. Never sent to the browser."""

    url: str
    headers: Mapping[str, str]
    expires_at: float


@dataclass(frozen=True)
class Format:
    """One stream of a video the browser can play: video, audio, or both (MP4 or WebM)."""

    itag: str
    kind: str
    """`video`, `audio`, or `muxed` (both, the 360p fallback)."""
    mime: str
    """MIME type with codecs, as `MediaSource.isTypeSupported` takes it."""
    height: int | None
    fps: float | None
    bitrate: float | None
    """Kilobits per second."""
    size: int | None
    language: str | None
    default: bool
    """For audio: the track played unless the user picks another (the original language)."""
    label: str | None
    stream: Stream

    def to_json(self) -> dict[str, JSONValue]:
        """What the browser learns about the format: never its URL."""
        return {
            "itag": self.itag,
            "kind": self.kind,
            "mime": self.mime,
            "height": self.height,
            "fps": self.fps,
            "bitrate": self.bitrate,
            "size": self.size,
            "language": self.language,
            "default": self.default,
            "label": self.label,
        }


@dataclass(frozen=True)
class Caption:
    """A subtitle track, in WebVTT."""

    id: str
    label: str
    language: str
    auto: bool
    stream: Stream

    def to_json(self) -> dict[str, JSONValue]:
        """What the browser learns about the track: never its URL."""
        return {"id": self.id, "label": self.label, "language": self.language, "auto": self.auto}


@dataclass(frozen=True)
class Media:
    """Every playable stream and caption track of a video, until `expires_at`."""

    formats: Mapping[str, Format]
    captions: Mapping[str, Caption]
    duration: float | None
    expires_at: float

    def to_json(self) -> dict[str, JSONValue]:
        """What the browser learns about the streams."""
        return {
            "duration": self.duration,
            "formats": [item.to_json() for item in self.formats.values()],
            "captions": [item.to_json() for item in self.captions.values()],
        }


def resolve_media(
    factory: YoutubeDLFactory,
    video: str,
    now: float | None = None,
    cache_dir: Path | None = None,
) -> Media:
    """The streams and captions of `video`.

    Only MP4 and WebM streams over HTTPS are kept: browsers play them with MediaSource.
    """
    with factory(media_params(cache_dir)) as downloader:
        info = downloader.extract_info(watch_url(video), download=False)
    if not info:
        raise LookupError(f"no streams for {video}")
    now = now or time.time()
    base_headers = _headers(info.get("http_headers"))
    formats: dict[str, Format] = {}
    raw_formats = [f for f in _list(info.get("formats")) if isinstance(f, Mapping)]
    audio_preference = max(
        (
            _optional_number(f.get("language_preference")) or 0.0
            for f in raw_formats
            if f.get("vcodec") == "none"
        ),
        default=0.0,
    )
    for raw in raw_formats:
        parsed = _format(raw, base_headers, now, audio_preference)
        if parsed is not None:
            formats[parsed.itag] = parsed
    captions: dict[str, Caption] = {}
    for auto, key in ((False, "subtitles"), (True, "automatic_captions")):
        tracks = info.get(key)
        if not isinstance(tracks, Mapping):
            continue
        for language, entries in tracks.items():
            # Automatic captions are offered in every language by machine
            # translation: keep only the original one.
            if auto and not str(language).endswith("-orig"):
                continue
            caption = _caption(str(language), entries, auto, base_headers, now)
            if caption is not None and caption.id not in captions:
                captions[caption.id] = caption
    if not formats:
        raise LookupError(f"no playable stream for {video}")
    return Media(
        formats=formats,
        captions=captions,
        duration=_optional_number(info.get("duration")),
        expires_at=min(f.stream.expires_at for f in formats.values()),
    )


def _format(
    raw: Mapping[str, object], base_headers: Mapping[str, str], now: float, audio_preference: float
) -> Format | None:
    itag = raw.get("format_id")
    url = raw.get("url")
    if not isinstance(itag, str) or not _FORMAT_ID_RE.match(itag):
        # e.g. "140-drc" (compressed dynamics) or storyboards; "251-1" is
        # one of the audio tracks of a dubbed video, and is kept.
        return None
    if raw.get("protocol") != "https" or not isinstance(url, str) or not url.startswith("https://"):
        return None
    ext = raw.get("ext")
    if ext not in ("mp4", "m4a", "webm"):
        return None
    vcodec, acodec = str(raw.get("vcodec") or "none"), str(raw.get("acodec") or "none")
    has_video, has_audio = vcodec != "none", acodec != "none"
    if has_video and has_audio:
        kind, codecs = "muxed", f"{vcodec}, {acodec}"
    elif has_video:
        kind, codecs = "video", vcodec
    elif has_audio:
        kind, codecs = "audio", acodec
    else:
        return None
    if kind != "muxed" and raw.get("container") not in ("mp4_dash", "m4a_dash", "webm_dash"):
        return None
    if kind == "muxed" and ext != "mp4":
        return None
    language = raw.get("language")
    preference = _optional_number(raw.get("language_preference")) or 0.0
    headers = {**base_headers, **_headers(raw.get("http_headers"))}
    return Format(
        itag=itag,
        kind=kind,
        mime=f"{'audio' if kind == 'audio' else 'video'}/{'webm' if ext == 'webm' else 'mp4'};"
        f' codecs="{codecs}"',
        height=_optional_int(raw.get("height")),
        fps=_optional_number(raw.get("fps")),
        bitrate=_optional_number(raw.get("tbr")),
        size=_optional_int(raw.get("filesize")),
        language=language if isinstance(language, str) else None,
        default=kind != "audio" or preference >= audio_preference,
        label=_optional_str(raw.get("format_note")),
        stream=Stream(url=url, headers=headers, expires_at=_expiry(url, now)),
    )


def _caption(
    language: str, entries: object, auto: bool, base_headers: Mapping[str, str], now: float
) -> Caption | None:
    for entry in _list(entries):
        if not isinstance(entry, Mapping) or entry.get("ext") != "vtt":
            continue
        url = entry.get("url")
        if not isinstance(url, str) or not url.startswith("https://"):
            continue
        name = _optional_str(entry.get("name")) or language
        code = language.removesuffix("-orig")
        label = f"{name.removesuffix(' (Original)')} (auto-generated)" if auto else name
        return Caption(
            id=f"{code}.auto" if auto else code,
            label=label,
            language=code,
            auto=auto,
            stream=Stream(
                url=url, headers=dict(base_headers), expires_at=now + STREAM_URL_LIFETIME
            ),
        )
    return None


def _headers(value: object) -> dict[str, str]:
    return {str(k): str(v) for k, v in value.items()} if isinstance(value, Mapping) else {}


def _list(value: object) -> list[object]:
    return value if isinstance(value, list) else []


def details(factory: YoutubeDLFactory, video: str) -> dict[str, JSONValue]:
    """Public details of a video, for its watch page."""
    url = watch_url(video)
    with factory(details_params()) as downloader:
        info = downloader.extract_info(url, download=False)
    if not info:
        raise LookupError(f"no information for {url}")
    return public_metadata(info, url)


def _expiry(url: str, now: float) -> float:
    expire = parse_qs(urlsplit(url).query).get("expire", [""])[0]
    if expire.isdigit():
        # Renew a little before the URL actually expires.
        return min(float(expire) - 60, now + STREAM_URL_LIFETIME)
    return now + STREAM_URL_LIFETIME


def _optional_str(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _optional_number(value: object) -> float | None:
    if isinstance(value, int | float) and not isinstance(value, bool):
        return float(value)
    return None


def _optional_int(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None
