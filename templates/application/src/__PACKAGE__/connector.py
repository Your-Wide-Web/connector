"""Save __NAME__ items by URL.

TODO: say what one saved item produces (keys, content, storage classes).
connectors/applications/youtube is a complete example.
"""

from typing import Final
from urllib.parse import urlsplit

from sediment_connector import ApplicationConnector, Archive

HOSTS: Final = frozenset({"example.org", "www.example.org"})
"""Hosts whose URLs this application saves. Keep in sync with network.domains."""


class __CLASS__Connector(ApplicationConnector):
    """Saves __NAME__ items by URL."""

    def accepts(self, url: str) -> bool:
        """Whether `url` is on one of `HOSTS`."""
        parts = urlsplit(url)
        return parts.scheme in {"http", "https"} and (parts.hostname or "") in HOSTS

    def save_item(self, url: str, archive: Archive) -> None:
        """Fetch the item at `url`, put its content into `archive`, then commit."""
        if not self.accepts(url):
            raise ValueError(f"not a __NAME__ URL: {url!r}")
        raise NotImplementedError("TODO: implement save_item")
