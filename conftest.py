"""Pytest configuration shared by every test in the repository.

Tests must be offline. This fixture makes any attempt to reach the network
fail loudly, without extra dependencies: DNS resolution and socket connections
outside Unix domain sockets raise `NetworkBlockedError`.
"""

import socket
from typing import Any

import pytest


class NetworkBlockedError(RuntimeError):
    """Raised when a test tries to use the network."""


def _blocked(*args: Any, **kwargs: Any) -> Any:
    raise NetworkBlockedError(
        "tests must not use the network; inject a fake transport instead (see AGENTS.md)"
    )


_real_connect = socket.socket.connect
_real_connect_ex = socket.socket.connect_ex


def _guarded_connect(self: socket.socket, address: Any) -> None:
    if self.family == socket.AF_UNIX:
        _real_connect(self, address)
        return
    _blocked()


def _guarded_connect_ex(self: socket.socket, address: Any) -> int:
    if self.family == socket.AF_UNIX:
        return _real_connect_ex(self, address)
    _blocked()
    return -1


@pytest.fixture(autouse=True)
def _block_network(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(socket.socket, "connect", _guarded_connect)
    monkeypatch.setattr(socket.socket, "connect_ex", _guarded_connect_ex)
    monkeypatch.setattr(socket, "getaddrinfo", _blocked)
    monkeypatch.setattr(socket, "gethostbyname", _blocked)
    monkeypatch.setattr(socket, "gethostbyname_ex", _blocked)
    monkeypatch.setattr(socket, "create_connection", _blocked)
