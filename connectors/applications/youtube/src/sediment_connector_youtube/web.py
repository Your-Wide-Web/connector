"""YouTube's website, as a signed-out browser sees it: pages and the innertube API.

yt-dlp resolves streams and downloads; it does not expose what the website
shows around a video (suggestions, comments, channel pages). Those come from
the data YouTube embeds in its pages (`ytInitialData`) and from the JSON API
its pages call (`/youtubei/v1/...`). `pages.py` turns both into plain data.

Requests are signed-out and carry no identity: no account, no stored cookies.
English is requested so that the parsers can rely on English texts.
"""

import json
import re
import threading
import zlib
from collections.abc import Mapping
from typing import Final
from urllib.parse import urlencode

from sediment_connector_youtube.upstream import Fetcher

ORIGIN: Final = "https://www.youtube.com"

LANGUAGE: Final = "en"
"""Language of the texts YouTube returns. The parsers read English."""

USER_AGENT: Final = "Mozilla/5.0 (X11; Linux x86_64; rv:140.0) Gecko/20100101 Firefox/140.0"
"""A common desktop browser: YouTube serves its desktop pages to it."""

CONSENT_COOKIE: Final = "SOCS=CAI"
"""Declines the cookie banner, which otherwise replaces pages in Europe.
The only cookie ever sent."""

DEFAULT_CLIENT_VERSION: Final = "2.20251201.01.00"
"""Version of the web client sent to the API until a page tells the current one."""

MAX_PAGE_BYTES: Final = 8 * 1024 * 1024
"""Pages larger than this are refused (they are around 1 MB)."""

_CLIENT_VERSION_RE: Final = re.compile(r'"INNERTUBE_CLIENT_VERSION"\s*:\s*"([0-9.]+)"')
_INITIAL_RE: Final = {
    name: re.compile(r'(?:var\s+|window\["?)' + name + r'(?:"\])?\s*=\s*')
    for name in ("ytInitialData", "ytInitialPlayerResponse")
}


class YouTubeError(Exception):
    """YouTube answered something unexpected (an error page, no data)."""


class Page:
    """The data embedded in a YouTube page."""

    def __init__(self, initial_data: Mapping[str, object], player: Mapping[str, object]) -> None:
        self.initial_data = initial_data
        """`ytInitialData`: what the page shows."""
        self.player = player
        """`ytInitialPlayerResponse` (watch pages only, else empty): the video's facts."""


def parse_page(html: str) -> tuple[Page, str | None]:
    """The data embedded in a page, and the web client version it announces."""
    decoder = json.JSONDecoder()
    found: dict[str, Mapping[str, object]] = {}
    for name, pattern in _INITIAL_RE.items():
        match = pattern.search(html)
        if match is None:
            continue
        try:
            value, _end = decoder.raw_decode(html, match.end())
        except ValueError:
            continue
        if isinstance(value, dict):
            found[name] = value
    if "ytInitialData" not in found:
        raise YouTubeError("the page holds no data (blocked or changed)")
    version = _CLIENT_VERSION_RE.search(html)
    page = Page(found["ytInitialData"], found.get("ytInitialPlayerResponse", {}))
    return page, version.group(1) if version else None


class YouTubeWeb:
    """Fetches pages and calls the API of www.youtube.com through a `Fetcher`."""

    def __init__(self, fetch: Fetcher) -> None:
        self._fetch = fetch
        self._client_version = DEFAULT_CLIENT_VERSION
        self._lock = threading.Lock()

    def page(self, path: str, params: Mapping[str, str] | None = None) -> Page:
        """The page at `path` (such as `/watch`).

        Pages are large: callers cache what they parse from them, not the pages.
        """
        query = {**(params or {}), "hl": LANGUAGE}
        html = self._get(f"{ORIGIN}{path}?{urlencode(query)}").decode("utf-8", errors="replace")
        page, version = parse_page(html)
        if version:
            with self._lock:
                self._client_version = version
        return page

    def api(self, endpoint: str, body: Mapping[str, object]) -> Mapping[str, object]:
        """Call `/youtubei/v1/<endpoint>` (`next`, `browse`, `search`) with `body`."""
        with self._lock:
            version = self._client_version
        payload = {
            "context": {"client": {"clientName": "WEB", "clientVersion": version, "hl": LANGUAGE}},
            **body,
        }
        raw = self._send(
            f"{ORIGIN}/youtubei/v1/{endpoint}?prettyPrint=false",
            {
                "Content-Type": "application/json",
                "X-YouTube-Client-Name": "1",
                "X-YouTube-Client-Version": version,
                "Origin": ORIGIN,
            },
            json.dumps(payload).encode("utf-8"),
        )
        try:
            value = json.loads(raw)
        except ValueError as error:
            raise YouTubeError("the API did not answer JSON") from error
        if not isinstance(value, dict):
            raise YouTubeError("the API did not answer an object")
        return value

    def get_text(self, url: str) -> str:
        """Any other text resource of YouTube (feeds, suggestions)."""
        return self._get(url).decode("utf-8", errors="replace")

    def _get(self, url: str) -> bytes:
        return self._send(url, {}, None)

    def _send(self, url: str, headers: Mapping[str, str], body: bytes | None) -> bytes:
        request_headers = {
            "User-Agent": USER_AGENT,
            "Accept-Language": f"{LANGUAGE};q=0.9",
            # Pages are ten times smaller compressed: much faster to load.
            "Accept-Encoding": "gzip, deflate",
            "Cookie": CONSENT_COOKIE,
            **headers,
        }
        response = self._fetch(url, request_headers, body)
        try:
            if response.status != 200:
                raise YouTubeError(f"YouTube answered {response.status}")
            data = response.read(MAX_PAGE_BYTES + 1)
            encoding = next(
                (v for k, v in response.headers.items() if k.lower() == "content-encoding"), ""
            )
        finally:
            response.close()
        if len(data) > MAX_PAGE_BYTES:
            raise YouTubeError("YouTube answered too much data")
        return _decompress(data, encoding.strip().lower())


def _decompress(data: bytes, encoding: str) -> bytes:
    """`data` decoded from its `Content-Encoding`, refusing more than `MAX_PAGE_BYTES`."""
    if encoding in ("", "identity"):
        return data
    if encoding not in ("gzip", "deflate"):
        raise YouTubeError(f"YouTube answered an unsupported encoding: {encoding}")
    # gzip has a header; deflate is a zlib stream.
    decoder = zlib.decompressobj(zlib.MAX_WBITS | 16 if encoding == "gzip" else zlib.MAX_WBITS)
    try:
        decoded = decoder.decompress(data, MAX_PAGE_BYTES + 1)
    except zlib.error as error:
        raise YouTubeError("YouTube answered corrupt compressed data") from error
    if len(decoded) > MAX_PAGE_BYTES or decoder.unconsumed_tail:
        raise YouTubeError("YouTube answered too much data")
    return decoded
