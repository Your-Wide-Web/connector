"""Import a Wikipedia edition from its official dump.

The dump is streamed from dumps.wikimedia.org, decompressed and parsed on the
fly, and every article (main namespace, redirects included) becomes one
archive entry keyed by its title. Nothing is held in memory but the current
page.
"""

import bz2
import urllib.request
from collections.abc import Callable, Sequence
from typing import BinaryIO, Final

from sediment_connector import Archive, Edition, StorageClass, WikiConnector
from sediment_connector_wikipedia.dumps import dump_url, page_url, parse_pages
from sediment_connector_wikipedia.editions import EDITIONS

ARTICLE_NAMESPACE: Final = 0
COMMIT_EVERY: Final = 10_000
"""Commit after this many pages, so an interrupted import keeps its progress."""

WIKITEXT_MIME: Final = "text/x-wiki; charset=utf-8"

# Wikimedia asks automated clients to identify themselves. This names the
# software only, never the user or the appliance.
USER_AGENT: Final = "SedimentWikipediaConnector/0.1 (+https://github.com/Your-Wide-Web/connector)"

type Opener = Callable[[str], BinaryIO]
"""Opens a URL for streaming. Replaced by a fake in tests."""


def open_url(url: str) -> BinaryIO:
    """Open `url` with urllib, identifying the connector."""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    response: BinaryIO = urllib.request.urlopen(request, timeout=60)
    return response


class WikipediaConnector(WikiConnector):
    """Imports Wikipedia editions from the official dumps."""

    def __init__(self, opener: Opener = open_url) -> None:
        self._open = opener

    def editions(self) -> Sequence[Edition]:
        """The editions listed in editions.py."""
        return EDITIONS

    def fetch(self, edition_id: str, archive: Archive) -> None:
        """Stream the latest dump of `edition_id` into `archive`, committing periodically."""
        if edition_id not in {edition.id for edition in EDITIONS}:
            raise ValueError(f"unknown Wikipedia edition {edition_id!r}")
        written = 0
        with self._open(dump_url(edition_id)) as response, bz2.BZ2File(response) as xml:
            for page in parse_pages(xml):
                if page.namespace != ARTICLE_NAMESPACE:
                    continue
                archive.put(
                    page.title,
                    page.text.encode("utf-8"),
                    mime=WIKITEXT_MIME,
                    storage_class=StorageClass.TEXT,
                    timestamp=page.timestamp,
                    metadata={
                        "url": page_url(edition_id, page.title),
                        "page_id": page.page_id,
                        "revision_id": page.revision_id,
                        "redirect": page.redirect,
                    },
                )
                written += 1
                if written % COMMIT_EVERY == 0:
                    archive.commit()
        archive.commit()
