"""The pooled fetcher, with fake connections: reuse, retries, redirects."""

import http.client
from collections.abc import Iterator
from typing import ClassVar

import pytest

from sediment_connector_youtube.upstream import PooledFetcher


class FakeRaw:
    """An `http.client.HTTPResponse` stand-in."""

    def __init__(self, status: int, body: bytes, headers: dict[str, str]) -> None:
        self.status = status
        self._body = body
        self._headers = headers
        self.will_close = False
        self.closed = False

    def getheaders(self) -> list[tuple[str, str]]:
        return list(self._headers.items())

    def read(self, size: int | None = None) -> bytes:
        chunk = self._body if size is None else self._body[:size]
        self._body = self._body[len(chunk) :]
        return chunk

    def isclosed(self) -> bool:
        return not self._body

    def close(self) -> None:
        self.closed = True


class FakeConnection:
    """An `HTTPSConnection` stand-in answering from `FakeConnection.answers`."""

    opened: ClassVar[list["FakeConnection"]] = []
    answers: ClassVar[dict[str, tuple[int, bytes, dict[str, str]]]] = {}
    stale: ClassVar[bool] = False

    def __init__(self, host: str, port: int | None = None, timeout: float = 0) -> None:
        self.host = host
        self.requests: list[str] = []
        self.closed = False
        self.used = 0
        FakeConnection.opened.append(self)

    def request(
        self, method: str, target: str, body: bytes | None = None, headers: object = None
    ) -> None:
        if FakeConnection.stale and self.used > 0:
            raise http.client.RemoteDisconnected("idle connection closed")
        self.used += 1
        self.requests.append(f"{method} {target}")
        self._target = target

    def getresponse(self) -> FakeRaw:
        status, body, headers = FakeConnection.answers[self._target]
        return FakeRaw(status, body, headers)

    def close(self) -> None:
        self.closed = True


@pytest.fixture(autouse=True)
def fake_connections(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    FakeConnection.opened = []
    FakeConnection.stale = False
    FakeConnection.answers = {
        "/a.jpg": (200, b"aaaa", {"Content-Type": "image/jpeg"}),
        "/b.jpg": (200, b"bbbb", {"Content-Type": "image/jpeg"}),
        "/old": (302, b"", {"Location": "/a.jpg"}),
    }
    monkeypatch.setattr(http.client, "HTTPSConnection", FakeConnection)
    yield


def fetch_all(fetch: PooledFetcher, url: str) -> bytes:
    response = fetch(url, {})
    try:
        return response.read()
    finally:
        response.close()


def test_connections_are_reused_once_a_response_was_read() -> None:
    fetch = PooledFetcher()

    assert fetch_all(fetch, "https://i.ytimg.com/a.jpg") == b"aaaa"
    assert fetch_all(fetch, "https://i.ytimg.com/b.jpg") == b"bbbb"

    assert len(FakeConnection.opened) == 1
    assert FakeConnection.opened[0].requests == ["GET /a.jpg", "GET /b.jpg"]


def test_a_response_closed_early_closes_its_connection() -> None:
    fetch = PooledFetcher()

    response = fetch("https://i.ytimg.com/a.jpg", {})
    response.read(1)
    response.close()
    fetch_all(fetch, "https://i.ytimg.com/b.jpg")

    assert len(FakeConnection.opened) == 2
    assert FakeConnection.opened[0].closed


def test_connections_closed_by_the_server_are_replaced() -> None:
    fetch = PooledFetcher()
    fetch_all(fetch, "https://i.ytimg.com/a.jpg")
    FakeConnection.stale = True

    assert fetch_all(fetch, "https://i.ytimg.com/b.jpg") == b"bbbb"
    assert len(FakeConnection.opened) == 2


def test_redirects_are_followed() -> None:
    assert fetch_all(PooledFetcher(), "https://i.ytimg.com/old") == b"aaaa"


def test_hosts_get_their_own_connections() -> None:
    fetch = PooledFetcher()

    fetch_all(fetch, "https://i.ytimg.com/a.jpg")
    fetch_all(fetch, "https://yt3.ggpht.com/a.jpg")

    assert [connection.host for connection in FakeConnection.opened] == [
        "i.ytimg.com",
        "yt3.ggpht.com",
    ]
