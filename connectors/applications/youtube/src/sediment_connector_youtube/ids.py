"""YouTube video ids and the archive keys derived from them."""

import re
from typing import Final
from urllib.parse import parse_qs, urlsplit

WATCH_URL: Final = "https://www.youtube.com/watch?v={video_id}"
"""Canonical URL of a video, used as its archive key. Drops tracking parameters like `si=`."""

INFO_SUFFIX: Final = "#info.json"
"""Suffix of the key holding a saved video's public metadata."""

THUMBNAIL_SUFFIX: Final = "#thumbnail"
"""Suffix of the key holding a saved video's thumbnail."""

VIDEO_ID_RE: Final = re.compile(r"^[A-Za-z0-9_-]{11}$")
_WATCH_HOSTS: Final = frozenset(
    {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"}
)
_PATH_PREFIXES: Final = ("/shorts/", "/embed/", "/live/")


def is_video_id(value: str) -> bool:
    """Whether `value` has the shape of a video id (11 URL-safe characters)."""
    return VIDEO_ID_RE.match(value) is not None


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
    if candidate and is_video_id(candidate):
        return candidate
    return None


def watch_url(video: str) -> str:
    """The canonical URL (and archive key) of a video id."""
    return WATCH_URL.format(video_id=video)
