"""__NAME__: an application with its own UI that saves items for offline use.

TODO: describe the API routes (the UI in `ui/` calls them) and what one saved
item produces (keys, content, storage classes). connectors/applications/youtube
is a complete example.
"""

from typing import Final
from urllib.parse import urlsplit

from sediment_connector import AppContext, ApplicationConnector, Archive, Request, Response, Router

HOSTS: Final = frozenset({"example.org", "www.example.org"})
"""Hosts whose URLs this application saves. Keep in sync with network.domains."""


class __CLASS__Connector(ApplicationConnector):
    """__NAME__ application."""

    def __init__(self) -> None:
        self._router = Router()
        self._router.add("GET", "/api/health", self._health)

    def accepts(self, url: str) -> bool:
        """Whether `url` is on one of `HOSTS`."""
        parts = urlsplit(url)
        return parts.scheme in {"http", "https"} and (parts.hostname or "") in HOSTS

    def save_item(self, url: str, archive: Archive) -> None:
        """Fetch the item at `url`, put its content into `archive`, then commit."""
        if not self.accepts(url):
            raise ValueError(f"not a __NAME__ URL: {url!r}")
        raise NotImplementedError("TODO: implement save_item")

    def handle(self, request: Request, context: AppContext) -> Response:
        """Answer the UI. Save items with `with context.save_job() as archive:`."""
        return self._router.dispatch(request)

    def _health(self, _request: Request, _params: dict[str, str]) -> Response:
        return Response.json({"status": "ok"})
