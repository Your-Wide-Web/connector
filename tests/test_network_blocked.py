import socket
import urllib.request

import pytest


def test_dns_resolution_is_blocked() -> None:
    with pytest.raises(RuntimeError, match="must not use the network"):
        socket.getaddrinfo("example.org", 443)


def test_tcp_connections_are_blocked() -> None:
    with (
        socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock,
        pytest.raises(RuntimeError, match="must not use the network"),
    ):
        sock.connect(("127.0.0.1", 9))


def test_http_requests_are_blocked() -> None:
    with pytest.raises(RuntimeError, match="must not use the network"):
        urllib.request.urlopen("http://example.org/", timeout=1)


def test_unix_domain_sockets_still_work() -> None:
    left, right = socket.socketpair(socket.AF_UNIX)
    with left, right:
        left.sendall(b"ping")
        assert right.recv(4) == b"ping"
