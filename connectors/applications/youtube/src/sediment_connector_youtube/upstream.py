"""Fetching from YouTube's servers on behalf of the browser.

The browser never talks to Google: video streams and images go through the
app, so they leave the box through the app's network exit and the browser
leaks nothing (no IP, cookies or referrer). Fetching goes through a `Fetcher`
so tests can pass a fake.
"""

import http.client
import re
import threading
import time
import urllib.error
import urllib.request
import urllib.response
from collections import OrderedDict
from collections.abc import Callable, Iterator, Mapping
from typing import Final, Protocol
from urllib.parse import urljoin, urlsplit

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
    """A simple fetcher, one connection per request (see `PooledFetcher`)."""
    request = urllib.request.Request(url, data=body, headers=dict(headers))
    try:
        raw = urllib.request.urlopen(request, timeout=TIMEOUT)
    except urllib.error.HTTPError as error:
        # An HTTP error is still a response: let the caller decide.
        return _UrllibResponse(error)
    return _UrllibResponse(raw)


MAX_REDIRECTS: Final = 5
IDLE_PER_HOST: Final = 8
"""Open connections kept per host between requests."""
_REDIRECTS: Final = frozenset({301, 302, 303, 307, 308})
_STALE_CONNECTION: Final = (
    http.client.RemoteDisconnected,
    http.client.CannotSendRequest,
    http.client.BadStatusLine,
    ConnectionResetError,
    BrokenPipeError,
)


class PooledFetcher:
    """The real fetcher: keeps HTTPS connections open between requests.

    Browsers do the same.
    A new TLS connection to YouTube costs a few round trips; reusing them makes
    pages of thumbnails load about three times faster. A connection goes back
    to the pool only once its response was read to the end.
    """

    def __init__(self, idle_per_host: int = IDLE_PER_HOST) -> None:
        self._idle: dict[str, list[http.client.HTTPSConnection]] = {}
        self._idle_per_host = idle_per_host
        self._lock = threading.Lock()

    def __call__(
        self, url: str, headers: Mapping[str, str], body: bytes | None = None
    ) -> UpstreamResponse:
        """Fetch `url`, following redirects."""
        for _ in range(MAX_REDIRECTS):
            response = self._send(url, headers, body)
            location = response.headers.get("Location") or response.headers.get("location")
            if response.status not in _REDIRECTS or not location:
                return response
            response.close()
            url = urljoin(url, location)
            if response.status == 303:
                body = None
        return self._send(url, headers, body)

    def _send(self, url: str, headers: Mapping[str, str], body: bytes | None) -> UpstreamResponse:
        parts = urlsplit(url)
        if parts.scheme != "https" or not parts.hostname:
            return urllib_fetch(url, headers, body)
        target = parts.path or "/"
        if parts.query:
            target += "?" + parts.query
        for attempt in range(2):
            connection, reused = self._take(parts.netloc, parts.hostname, parts.port)
            try:
                connection.request(
                    "POST" if body is not None else "GET", target, body=body, headers=dict(headers)
                )
                raw = connection.getresponse()
            except _STALE_CONNECTION:
                connection.close()
                if reused and attempt == 0:
                    continue  # The server closed an idle connection: open a new one.
                raise
            except BaseException:
                connection.close()
                raise
            return _PooledResponse(self, parts.netloc, connection, raw)
        raise OSError(f"cannot reach {parts.hostname}")

    def _take(
        self, key: str, host: str, port: int | None
    ) -> tuple[http.client.HTTPSConnection, bool]:
        with self._lock:
            idle = self._idle.get(key)
            if idle:
                return idle.pop(), True
        return http.client.HTTPSConnection(host, port, timeout=TIMEOUT), False

    def _give_back(self, key: str, connection: http.client.HTTPSConnection) -> None:
        with self._lock:
            idle = self._idle.setdefault(key, [])
            if len(idle) < self._idle_per_host:
                idle.append(connection)
                return
        connection.close()


class _PooledResponse:
    def __init__(
        self,
        pool: PooledFetcher,
        key: str,
        connection: http.client.HTTPSConnection,
        raw: http.client.HTTPResponse,
    ) -> None:
        self._pool = pool
        self._key = key
        self._connection: http.client.HTTPSConnection | None = connection
        self._raw = raw
        self.status = raw.status
        self.headers = {name: value for name, value in raw.getheaders()}

    def read(self, size: int = -1, /) -> bytes:
        return self._raw.read() if size < 0 else self._raw.read(size)

    def close(self) -> None:
        connection, self._connection = self._connection, None
        if connection is None:
            return
        if self._raw.isclosed() and not self._raw.will_close:
            self._pool._give_back(self._key, connection)
        else:
            # Not read to the end (a seek in a video): the connection is busy.
            self._raw.close()
            connection.close()


RETRY_DELAYS: Final = (0.25, 0.5)
"""Waits before asking again for a media URL YouTube refused."""
_TRANSIENT: Final = frozenset({403, 429, 500, 502, 503})


def fetch_media(
    fetch: Fetcher,
    url: str,
    headers: Mapping[str, str],
    sleep: Callable[[float], None] = time.sleep,
) -> UpstreamResponse:
    """Fetch a stream URL, asking again when refused.

    YouTube's media servers refuse some requests at random (403), more so
    when many arrive together; the same URL is served a moment later.
    """
    response = fetch(url, headers)
    for delay in RETRY_DELAYS:
        if response.status not in _TRANSIENT:
            break
        response.close()
        sleep(delay)
        response = fetch(url, headers)
    return response


def proxy(
    fetch: Fetcher,
    url: str,
    headers: Mapping[str, str],
    range_header: str | None,
    sleep: Callable[[float], None] = time.sleep,
) -> Response:
    """Stream `url` back to the browser, passing its `Range` header through."""
    forwarded = dict(headers)
    if range_header:
        forwarded["Range"] = range_header
    upstream = fetch_media(fetch, url, forwarded, sleep)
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
