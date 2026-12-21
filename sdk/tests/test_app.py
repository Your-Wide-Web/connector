"""The application runtime: routing, save jobs and the Unix socket server."""

import http.client
import json
import socket
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest

from sediment_connector import (
    AppContext,
    ApplicationConnector,
    Archive,
    Request,
    Response,
    Router,
)
from sediment_connector.serve import UnixHTTPServer, make_handler


def test_router_matches_parameters_and_reports_404_and_405() -> None:
    router = Router()
    router.add("GET", "/api/items/{id}", lambda _r, p: Response.json(p))

    found = router.dispatch(Request.from_target("GET", "/api/items/abc?x=1"))

    assert found.status == 200
    assert found.body == b'{"id": "abc"}'
    assert router.dispatch(Request.from_target("GET", "/api/items/a/b")).status == 404
    assert router.dispatch(Request.from_target("POST", "/api/items/abc")).status == 405


def test_router_treats_pattern_characters_literally() -> None:
    router = Router()
    router.add("GET", "/api/a.b", lambda _r, _p: Response())

    assert router.dispatch(Request.from_target("GET", "/api/a.b")).status == 200
    assert router.dispatch(Request.from_target("GET", "/api/axb")).status == 404


def test_request_parses_query_and_lowercases_headers() -> None:
    request = Request.from_target("get", "/api/s?q=a+b&q=c", {"X-Thing": "1"}, b'{"k": 2}')

    assert request.method == "GET"
    assert request.param("q") == "a b"
    assert request.param("missing") is None
    assert request.headers == {"x-thing": "1"}
    assert request.json() == {"k": 2}


def test_save_job_hands_committed_work_to_the_outbox(tmp_path: Path) -> None:
    context = AppContext(tmp_path / "data", tmp_path / "staging")

    with context.save_job() as archive:
        archive.put("k", b"v", mime="text/plain")
        archive.commit()

    [job] = context.outbox()
    assert (job / "entries.jsonl").read_text().splitlines()[-1] == '{"op":"commit"}'
    assert not list((tmp_path / "staging" / "work").iterdir())


def test_save_job_is_discarded_when_it_fails(tmp_path: Path) -> None:
    context = AppContext(tmp_path / "data", tmp_path / "staging")

    with pytest.raises(RuntimeError), context.save_job() as archive:
        archive.put("k", b"v", mime="text/plain")
        raise RuntimeError("download failed")

    assert context.outbox() == []
    assert not list((tmp_path / "staging" / "work").iterdir())


def test_save_jobs_sort_in_creation_order(tmp_path: Path) -> None:
    context = AppContext(tmp_path / "data", tmp_path / "staging")
    for value in (b"1", b"2", b"3"):
        with context.save_job() as archive:
            archive.put("k", value, mime="text/plain")
            archive.commit()

    blobs = [next((job / "blobs").iterdir()).read_bytes() for job in context.outbox()]

    assert blobs == [b"1", b"2", b"3"]


class EchoApp(ApplicationConnector):
    def accepts(self, url: str) -> bool:
        return False

    def save_item(self, url: str, archive: Archive) -> None:
        raise ValueError(url)

    def handle(self, request: Request, context: AppContext) -> Response:
        if request.path == "/api/stream":
            return Response(200, {"Content-Type": "text/plain"}, iter([b"a", b"", b"bc"]))
        if request.path == "/api/fail":
            raise RuntimeError("boom")
        return Response.json({"method": request.method, "body": request.body.decode()})


class UnixConnection(http.client.HTTPConnection):
    def __init__(self, path: Path) -> None:
        super().__init__("localhost")
        self.path = path

    def connect(self) -> None:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.connect(str(self.path))
        self.sock = sock


@pytest.fixture
def server(tmp_path: Path) -> Iterator[Path]:
    path = tmp_path / "app.sock"
    context = AppContext(tmp_path / "data", tmp_path / "staging")
    httpd = UnixHTTPServer(str(path), make_handler(EchoApp(), context, None))
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield path
    httpd.shutdown()
    httpd.server_close()


def request(path: Path, method: str, target: str, body: bytes | None = None) -> tuple[int, bytes]:
    connection = UnixConnection(path)
    connection.request(method, target, body=body)
    response = connection.getresponse()
    data = response.read()
    connection.close()
    return response.status, data


def test_serves_the_api_over_a_unix_socket(server: Path) -> None:
    status, data = request(server, "POST", "/api/echo", b"hello")

    assert status == 200
    assert json.loads(data) == {"method": "POST", "body": "hello"}


def test_streams_iterable_bodies_with_chunked_encoding(server: Path) -> None:
    assert request(server, "GET", "/api/stream") == (200, b"abc")


def test_a_failing_handler_answers_500_and_the_server_keeps_running(server: Path) -> None:
    status, data = request(server, "GET", "/api/fail")

    assert status == 500
    assert json.loads(data) == {"error": "internal error"}
    assert request(server, "GET", "/api/ok")[0] == 200


def test_ui_paths_are_not_served_inside_sediment(server: Path) -> None:
    assert request(server, "GET", "/index.html")[0] == 404
