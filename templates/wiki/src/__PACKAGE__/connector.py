"""Import __NAME__ from its official dumps.

TODO: say where the dumps are, which file is used and what one page produces.
connectors/wikis/wikipedia is a complete example.
"""

from collections.abc import Sequence
from typing import Final

from sediment_connector import Archive, Edition, WikiConnector

EDITIONS: Final = (Edition(id="en", name="__NAME__ (English)", language="en"),)
"""Editions offered. Keep in sync with `editions` in manifest.toml."""


class __CLASS__Connector(WikiConnector):
    """Imports __NAME__ editions from dumps."""

    def editions(self) -> Sequence[Edition]:
        """The editions in `EDITIONS`."""
        return EDITIONS

    def fetch(self, edition_id: str, archive: Archive) -> None:
        """Stream the latest dump of `edition_id` into `archive`, committing periodically."""
        if edition_id not in {edition.id for edition in EDITIONS}:
            raise ValueError(f"unknown edition {edition_id!r}")
        raise NotImplementedError("TODO: implement fetch")
