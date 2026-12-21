"""Fetching from YouTube's servers on behalf of the browser.

The browser never talks to Google: video streams and thumbnails go through the
app, so they leave the box through the app's network exit and the browser
leaks nothing (no IP, cookies or referrer). Fetching goes through a `Fetcher`
so tests can pass a fake.
"""

import threading
import urllib.error
import urllib.request
import urllib.response
from collections import OrderedDict
from collections.abc import Callable, Iterator, Mapping
from typing import Final, Protocol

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


type Fetcher = Callable[[str, Mapping[str, str]], UpstreamResponse]
"""Send a GET request with headers and return the response, whatever its status."""


class _UrllibResponse:
    def __init__(self, raw: urllib.response.addinfourl) -> None:
        self._raw = raw
        self.status = int(raw.status or 0)
        self.headers = {name: value for name, value in raw.headers.items()}

    def read(self, size: int = -1, /) -> bytes:
        return self._raw.read(size)

    def close(self) -> None:
        self._raw.close()


def urllib_fetch(url: str, headers: Mapping[str, str]) -> UpstreamResponse:
    """The real fetcher, using the standard library."""
    request = urllib.request.Request(url, headers=dict(headers))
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


class ThumbnailCache:
    """Recently served thumbnails, so scrolling back does not refetch them."""

    def __init__(self, fetch: Fetcher, capacity: int = 256) -> None:
        self._fetch = fetch
        self._capacity = capacity
        self._items: OrderedDict[str, tuple[str, bytes]] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, video: str) -> Response:
        """The thumbnail of `video` (an already validated id)."""
        with self._lock:
            cached = self._items.get(video)
            if cached is not None:
                self._items.move_to_end(video)
        if cached is None:
            upstream = self._fetch(f"https://i.ytimg.com/vi/{video}/hqdefault.jpg", {})
            try:
                if upstream.status != 200:
                    return Response.error(502, f"upstream answered {upstream.status}")
                cached = (upstream.headers.get("Content-Type", "image/jpeg"), upstream.read())
            finally:
                upstream.close()
            with self._lock:
                self._items[video] = cached
                while len(self._items) > self._capacity:
                    self._items.popitem(last=False)
        mime, data = cached
        return Response(
            200, {"Content-Type": mime, "Cache-Control": "private, max-age=86400"}, data
        )
