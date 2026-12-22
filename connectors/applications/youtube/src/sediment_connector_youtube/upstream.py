"""Fetching from YouTube's servers on behalf of the browser.

The browser never talks to Google: video streams and images go through the
app, so they leave the box through the app's network exit and the browser
leaks nothing (no IP, cookies or referrer). Fetching goes through a `Fetcher`
so tests can pass a fake.
"""

import re
import threading
import urllib.error
import urllib.request
import urllib.response
from collections import OrderedDict
from collections.abc import Iterator, Mapping
from typing import Final, Protocol
from urllib.parse import urlsplit

from sediment_connector import Response

CHUNK_SIZE: Final = 256 * 1024
"""Bytes read from upstream per chunk when proxying a stream."""

TIMEOUT: Final = 30.0
"""Seconds before giving up on an upstream request."""

_FORWARDED_HEADERS: Final = ("Content-Type", "Content-Length", "Content-Range", "Accept-Ranges")


class UpstreamResponse(Protocol):
    """An HTTP response being read from upstream."""

    @property
    def status(self) -> int:
        """HTTP status code."""
        ...

    @property
    def headers(self) -> Mapping[str, str]:
        """Response headers."""
        ...

    def read(self, size: int = -1, /) -> bytes:
        """Read at most `size` bytes; empty at the end."""
        ...

    def close(self) -> None:
        """Release the connection."""
        ...


class Fetcher(Protocol):
    """Sends a request and returns the response, whatever its status.

    A GET, or a POST when there is a body.
    """

    def __call__(
        self, url: str, headers: Mapping[str, str], body: bytes | None = None
    ) -> UpstreamResponse:
        """Fetch `url`."""
        ...


class _UrllibResponse:
    def __init__(self, raw: urllib.response.addinfourl) -> None:
        self._raw = raw
        self.status = int(raw.status or 0)
        self.headers = {name: value for name, value in raw.headers.items()}

    def read(self, size: int = -1, /) -> bytes:
        return self._raw.read(size)

    def close(self) -> None:
        self._raw.close()


def urllib_fetch(
    url: str, headers: Mapping[str, str], body: bytes | None = None
) -> UpstreamResponse:
    """The real fetcher, using the standard library."""
    request = urllib.request.Request(url, data=body, headers=dict(headers))
    try:
        raw = urllib.request.urlopen(request, timeout=TIMEOUT)
    except urllib.error.HTTPError as error:
        # An HTTP error is still a response: let the caller decide.
        return _UrllibResponse(error)
    return _UrllibResponse(raw)


def proxy(
    fetch: Fetcher, url: str, headers: Mapping[str, str], range_header: str | None
) -> Response:
    """Stream `url` back to the browser, passing its `Range` header through."""
    forwarded = dict(headers)
    if range_header:
        forwarded["Range"] = range_header
    upstream = fetch(url, forwarded)
    if upstream.status not in (200, 206):
        upstream.close()
        return Response.error(502, f"upstream answered {upstream.status}")
    response_headers = {
        name: upstream.headers[name] for name in _FORWARDED_HEADERS if name in upstream.headers
    }
    response_headers.setdefault("Accept-Ranges", "bytes")
    response_headers["Cache-Control"] = "no-store"
    return Response(upstream.status, response_headers, _chunks(upstream))


def _chunks(upstream: UpstreamResponse) -> Iterator[bytes]:
    try:
        while chunk := upstream.read(CHUNK_SIZE):
            yield chunk
    finally:
        upstream.close()


IMAGE_HOSTS: Final = re.compile(
    r"^(i[0-9]?\.ytimg\.com|yt[0-9]\.ggpht\.com|yt[0-9]\.googleusercontent\.com)$"
)
"""Hosts of YouTube's images (thumbnails, avatars, banners). The image proxy
fetches nothing else, so it cannot be used to reach other hosts."""


def is_image_url(url: str) -> bool:
    """Whether `url` is an HTTPS URL of one of YouTube's image hosts."""
    parts = urlsplit(url)
    return parts.scheme == "https" and IMAGE_HOSTS.match(parts.hostname or "") is not None


class ImageCache:
    """Recently served images, so scrolling back does not fetch them again."""

    def __init__(self, fetch: Fetcher, capacity: int = 512) -> None:
        self._fetch = fetch
        self._capacity = capacity
        self._items: OrderedDict[str, tuple[str, bytes]] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, url: str) -> Response:
        """The image at `url`, which must pass `is_image_url`."""
        if not is_image_url(url):
            return Response.error(400, "not a YouTube image URL")
        with self._lock:
            cached = self._items.get(url)
            if cached is not None:
                self._items.move_to_end(url)
        if cached is None:
            upstream = self._fetch(url, {})
            try:
                if upstream.status != 200:
                    return Response.error(502, f"upstream answered {upstream.status}")
                mime = upstream.headers.get("Content-Type", "image/jpeg")
                if not mime.startswith("image/"):
                    return Response.error(502, "upstream did not answer an image")
                cached = (mime, upstream.read())
            finally:
                upstream.close()
            with self._lock:
                self._items[url] = cached
                while len(self._items) > self._capacity:
                    self._items.popitem(last=False)
        mime, data = cached
        return Response(
            200, {"Content-Type": mime, "Cache-Control": "private, max-age=86400"}, data
        )
