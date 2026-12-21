"""Run an application connector the way Sediment does.

Inside Sediment (in the app's sandbox):

    python -m sediment_connector.serve /app/manifest.toml

listens for HTTP/1.1 on the Unix socket `$SEDIMENT_APP_SOCKET`, with the app's
private directory `$SEDIMENT_APP_DATA` and staging directory
`$SEDIMENT_APP_STAGING`. Sediment forwards `/apps/<id>/api/...` here as
`/api/...`.

For UI development, without Sediment:

    just app-dev youtube

serves the connector's `ui/` folder and its API on TCP, with data and staging
directories under `.dev/<id>/`.
"""

import argparse
import mimetypes
import os
import signal
import socket
import socketserver
import sys
import threading
from collections.abc import Iterable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Final

from sediment_connector.app import AppContext, Request, Response
from sediment_connector.connector import ApplicationConnector
from sediment_connector.entrypoint import load_entrypoint
from sediment_connector.manifest import load_manifest

MAX_BODY: Final = 16 * 1024 * 1024
"""Largest request body accepted. The UI only sends small JSON documents."""


def make_handler(
    connector: ApplicationConnector, context: AppContext, ui_dir: Path | None
) -> type[BaseHTTPRequestHandler]:
    """A request handler class bound to `connector`. With `ui_dir`, also serves the UI."""

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "sediment-app"

        def do_GET(self) -> None:
            self._serve()

        def do_HEAD(self) -> None:
            self._serve()

        def do_POST(self) -> None:
            self._serve()

        def do_PUT(self) -> None:
            self._serve()

        def do_DELETE(self) -> None:
            self._serve()

        def address_string(self) -> str:
            return "unix" if isinstance(self.client_address, str) else str(self.client_address[0])

        def log_request(self, code: int | str = "-", size: int | str = "-") -> None:
            # No access log: request paths hold search queries, which are the
            # user's personal data. Errors are still logged.
            del code, size

        def _serve(self) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_BODY:
                self._send(Response.error(413, "request body too large"))
                return
            body = self.rfile.read(length) if length else b""
            request = Request.from_target(self.command, self.path, dict(self.headers), body)
            if not request.path.startswith("/api/"):
                # Inside Sediment, Sediment serves the UI; only the API reaches the app.
                self._send(
                    _static(ui_dir, request.path) if ui_dir else Response.error(404, "not found")
                )
                return
            try:
                response = connector.handle(request, context)
            except Exception as error:
                self.log_error("%s %s failed: %r", request.method, request.path, error)
                response = Response.error(500, "internal error")
            self._send(response)

        def _send(self, response: Response) -> None:
            self.send_response(response.status)
            headers = dict(response.headers)
            body = response.body
            chunked = False
            if isinstance(body, bytes):
                headers["Content-Length"] = str(len(body))
            elif "Content-Length" not in headers:
                headers["Transfer-Encoding"] = "chunked"
                chunked = True
            for name, value in headers.items():
                self.send_header(name, value)
            self.end_headers()
            if self.command == "HEAD":
                _close(body)
                return
            try:
                if isinstance(body, bytes):
                    self.wfile.write(body)
                else:
                    for chunk in body:
                        if chunked and chunk:
                            self.wfile.write(f"{len(chunk):x}\r\n".encode() + chunk + b"\r\n")
                        elif chunk:
                            self.wfile.write(chunk)
                    if chunked:
                        self.wfile.write(b"0\r\n\r\n")
            except (BrokenPipeError, ConnectionResetError):
                # The browser went away (e.g. the user seeked in a video).
                self.close_connection = True
            finally:
                _close(body)

    return Handler


def _close(body: bytes | Iterable[bytes]) -> None:
    close = getattr(body, "close", None)
    if callable(close):
        close()


def _static(ui_dir: Path, path: str) -> Response:
    relative = path.lstrip("/") or "index.html"
    target = (ui_dir / relative).resolve()
    if not target.is_relative_to(ui_dir.resolve()) or not target.is_file():
        return Response.error(404, "not found")
    mime = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
    return Response(200, {"Content-Type": mime}, target.read_bytes())


class UnixHTTPServer(ThreadingHTTPServer):
    """A threading HTTP server on a Unix socket."""

    address_family = socket.AF_UNIX
    daemon_threads = True

    def __init__(self, path: str, handler: type[BaseHTTPRequestHandler]) -> None:
        # socketserver types addresses as (host, port); a Unix socket uses a path.
        super().__init__(path, handler)  # type: ignore[arg-type]

    def server_bind(self) -> None:
        """Bind the socket, replacing a stale socket file left by a previous run."""
        path = Path(str(self.server_address))
        path.unlink(missing_ok=True)
        socketserver.TCPServer.server_bind(self)
        self.server_name = "sediment-app"
        self.server_port = 0


def load_application(manifest_path: Path) -> ApplicationConnector:
    """Load and instantiate the application connector described by `manifest_path`."""
    manifest = load_manifest(manifest_path)
    connector_class = load_entrypoint(manifest)
    connector = connector_class()
    if not isinstance(connector, ApplicationConnector):
        raise SystemExit(f"{manifest.id} is not an application connector")
    return connector


def main(argv: list[str] | None = None) -> None:
    """Command-line entry point."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0] if __doc__ else None)
    parser.add_argument("manifest", type=Path, help="the connector's manifest.toml")
    parser.add_argument(
        "--dev", metavar="HOST:PORT", help="serve UI and API on TCP for development"
    )
    args = parser.parse_args(argv)

    manifest_path: Path = args.manifest
    connector = load_application(manifest_path)
    folder = manifest_path.resolve().parent
    server: ThreadingHTTPServer
    if args.dev:
        host, _, port = str(args.dev).rpartition(":")
        dev_dir = Path(".dev") / folder.name
        context = AppContext(dev_dir / "data", dev_dir / "staging")
        handler = make_handler(connector, context, folder / "ui")
        server = ThreadingHTTPServer((host or "127.0.0.1", int(port)), handler)
        server.daemon_threads = True
        print(f"serving {folder.name} on http://{host or '127.0.0.1'}:{port}/", file=sys.stderr)
    else:
        context = AppContext(Path(_env("SEDIMENT_APP_DATA")), Path(_env("SEDIMENT_APP_STAGING")))
        server = UnixHTTPServer(_env("SEDIMENT_APP_SOCKET"), make_handler(connector, context, None))

    def stop(_signum: int, _frame: object) -> None:
        # shutdown() blocks until serve_forever() returns: call it elsewhere.
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    print("listening", file=sys.stderr, flush=True)
    server.serve_forever()
    server.server_close()


def _env(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise SystemExit(f"{name} is not set; run inside Sediment or use --dev")
    return value


if __name__ == "__main__":
    main()
