"""What an application connector needs to be a web application inside Sediment.

An application connector serves an HTTP API that its UI (the `ui/` folder)
calls. Sediment serves the UI itself and forwards every request under
`/apps/<id>/api/` to the connector, which answers through
`ApplicationConnector.handle`. This module holds the plain types for that:
`Request`, `Response`, a small `Router`, and the `AppContext` giving access to
the app's private directory and to save jobs.

Save jobs implement the outbox protocol described in docs/archive.md: each job
writes its own staging directory under `<staging>/work/`, and hands it to
Sediment by renaming it into `<staging>/outbox/` once committed.
"""

import json
import os
import re
import secrets
import shutil
import time
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final
from urllib.parse import parse_qs, urlsplit

from sediment_connector.archive import Archive, StagingArchive

WORK_DIR: Final = "work"
"""Subdirectory of the staging directory holding save jobs in progress."""

OUTBOX_DIR: Final = "outbox"
"""Subdirectory of the staging directory holding finished jobs, for Sediment to ingest."""


@dataclass(frozen=True)
class Request:
    """An HTTP request forwarded by Sediment. `path` starts with `/api/`."""

    method: str
    path: str
    query: Mapping[str, list[str]] = field(default_factory=dict)
    headers: Mapping[str, str] = field(default_factory=dict)
    """Header names are lower-case."""
    body: bytes = b""

    @classmethod
    def from_target(
        cls,
        method: str,
        target: str,
        headers: Mapping[str, str] | None = None,
        body: bytes = b"",
    ) -> "Request":
        """Build a request from a method and a request target such as `/api/x?q=1`."""
        parts = urlsplit(target)
        lowered = {name.lower(): value for name, value in (headers or {}).items()}
        return cls(method.upper(), parts.path, parse_qs(parts.query), lowered, body)

    def param(self, name: str) -> str | None:
        """First value of query parameter `name`, if present."""
        values = self.query.get(name)
        return values[0] if values else None

    def json(self) -> object:
        """The body parsed as JSON. Raises `ValueError` if it is not JSON."""
        return json.loads(self.body or b"null")


type Body = bytes | Iterable[bytes]
"""A response body: bytes, or an iterable of chunks streamed as they come."""


@dataclass
class Response:
    """An HTTP response. Set `Content-Length` yourself when streaming a known size."""

    status: int = 200
    headers: dict[str, str] = field(default_factory=dict)
    body: Body = b""

    @classmethod
    def json(cls, value: object, status: int = 200) -> "Response":
        """A JSON response."""
        payload = json.dumps(value, ensure_ascii=False).encode("utf-8")
        return cls(status, {"Content-Type": "application/json"}, payload)

    @classmethod
    def error(cls, status: int, message: str) -> "Response":
        """A JSON error: `{"error": message}`."""
        return cls.json({"error": message}, status)


type Handler = Callable[[Request, dict[str, str]], Response]
"""A route handler: the request and the path parameters (`{name}` segments)."""

_PARAM_RE: Final = re.compile(r"\{([a-z_]+)\}")


class Router:
    """Maps `(method, path pattern)` to handlers. Patterns use `{name}` for one segment.

    Example: `router.add("GET", "/api/videos/{id}", handler)`.
    """

    def __init__(self) -> None:
        self._routes: list[tuple[str, re.Pattern[str], Handler]] = []

    def add(self, method: str, pattern: str, handler: Handler) -> None:
        """Register `handler` for `method` requests whose path matches `pattern`."""
        regex = _PARAM_RE.sub(
            r"(?P<\1>[^/]+)", re.escape(pattern).replace(r"\{", "{").replace(r"\}", "}")
        )
        self._routes.append((method.upper(), re.compile(f"^{regex}$"), handler))

    def dispatch(self, request: Request) -> Response:
        """Call the matching handler: 404 if no pattern matches, 405 if the method does not."""
        path_matched = False
        for method, regex, handler in self._routes:
            match = regex.match(request.path)
            if match is None:
                continue
            path_matched = True
            if method == request.method:
                return handler(request, match.groupdict())
        if path_matched:
            return Response.error(405, f"method {request.method} not allowed")
        return Response.error(404, f"no route for {request.path}")


class AppContext:
    """The app's view of its sandbox: a private data directory and save jobs.

    Inside Sediment, `data_dir` is `/data` and `staging_dir` is `/staging`.
    `data_dir` is for the app's own files, such as its user database: it is
    private to the user and never ends up in a `.sediment` file.
    """

    def __init__(self, data_dir: Path, staging_dir: Path) -> None:
        self.data_dir = data_dir
        self.staging_dir = staging_dir
        for directory in (data_dir, staging_dir / WORK_DIR, staging_dir / OUTBOX_DIR):
            directory.mkdir(parents=True, exist_ok=True)

    @contextmanager
    def save_job(self) -> Iterator[Archive]:
        """An archive for one save job, handed to Sediment when the block exits.

        Commit what you put; uncommitted puts are not ingested. If the block
        raises, the job is discarded.
        """
        name = f"{time.time_ns():020d}-{secrets.token_hex(4)}"
        work = self.staging_dir / WORK_DIR / name
        archive = StagingArchive(work)
        try:
            yield archive
        except BaseException:
            archive.close()
            shutil.rmtree(work, ignore_errors=True)
            raise
        archive.close()
        # Same file system: an atomic hand-over to Sediment.
        os.rename(work, self.staging_dir / OUTBOX_DIR / name)

    def outbox(self) -> list[Path]:
        """Finished jobs waiting for Sediment, oldest first (useful in tests)."""
        return sorted((self.staging_dir / OUTBOX_DIR).iterdir())
