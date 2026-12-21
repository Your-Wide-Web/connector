"""Pure functions about Wikimedia dumps: where they are and how to read them.

Dumps are listed at https://dumps.wikimedia.org/backup-index.html. The
`pages-articles-multistream` dump holds the current revision of every page,
without talk or user pages' history; it is the one Wikimedia recommends for
offline readers.
"""

import re
import xml.etree.ElementTree as ElementTree
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from typing import Final
from urllib.parse import quote

from sediment_connector import BinaryReader

DUMPS_BASE_URL: Final = "https://dumps.wikimedia.org"
DEFAULT_DUMP: Final = "pages-articles-multistream.xml.bz2"
LATEST: Final = "latest"

_EDITION_RE: Final = re.compile(r"^[a-z]{2,3}(-[a-z0-9]+)*$")
_DATE_RE: Final = re.compile(r"^\d{8}$")


class DumpFormatError(ValueError):
    """The dump does not have the expected MediaWiki XML structure."""


@dataclass(frozen=True)
class Page:
    """One page of a dump, current revision only. Contributor names are never read."""

    title: str
    namespace: int
    page_id: int
    revision_id: int
    timestamp: datetime
    text: str
    redirect: str | None


def database_name(edition_id: str) -> str:
    """Wikimedia database name of an edition: `en` → `enwiki`, `zh-yue` → `zh_yuewiki`."""
    if not _EDITION_RE.match(edition_id):
        raise ValueError(f"not a Wikipedia edition id: {edition_id!r}")
    return edition_id.replace("-", "_") + "wiki"


def dump_url(edition_id: str, date: str = LATEST, dump: str = DEFAULT_DUMP) -> str:
    """URL of a dump file, e.g. https://dumps.wikimedia.org/enwiki/latest/enwiki-latest-....

    Args:
        edition_id: Edition id, e.g. `en`.
        date: `latest`, or a dump date as `YYYYMMDD`.
        dump: Dump file suffix, e.g. `pages-articles-multistream.xml.bz2`.
    """
    if date != LATEST:
        if not _DATE_RE.match(date):
            raise ValueError(f"dump date must be 'latest' or YYYYMMDD, got {date!r}")
        datetime.strptime(date, "%Y%m%d")  # raises ValueError on an impossible date
    database = database_name(edition_id)
    return f"{DUMPS_BASE_URL}/{database}/{date}/{database}-{date}-{dump}"


def page_url(edition_id: str, title: str) -> str:
    """Public URL of a page, e.g. `https://en.wikipedia.org/wiki/Albert_Einstein`."""
    database_name(edition_id)
    return f"https://{edition_id}.wikipedia.org/wiki/{quote(title.replace(' ', '_'))}"


def parse_pages(xml: BinaryReader) -> Iterator[Page]:
    """Stream the pages of an uncompressed MediaWiki XML dump, in constant memory."""
    root: ElementTree.Element | None = None
    for event, element in ElementTree.iterparse(xml, events=("start", "end")):
        if event == "start":
            if root is None:
                root = element
            continue
        if element.tag.rsplit("}", 1)[-1] != "page":
            continue
        yield _page(element)
        # Drop parsed pages so memory stays flat on multi-gigabyte dumps.
        if root is not None:
            root.clear()


def _page(element: ElementTree.Element) -> Page:
    title = element.findtext("{*}title")
    page_id = element.findtext("{*}id")
    revision = element.find("{*}revision")
    if not title or not page_id or revision is None:
        raise DumpFormatError("page without title, id or revision")
    revision_id = revision.findtext("{*}id")
    timestamp = revision.findtext("{*}timestamp")
    if not revision_id or not timestamp:
        raise DumpFormatError(f"page {title!r}: revision without id or timestamp")
    redirect = element.find("{*}redirect")
    try:
        return Page(
            title=title,
            namespace=int(element.findtext("{*}ns") or "0"),
            page_id=int(page_id),
            revision_id=int(revision_id),
            timestamp=datetime.fromisoformat(timestamp),
            text=revision.findtext("{*}text") or "",
            redirect=redirect.get("title") if redirect is not None else None,
        )
    except ValueError as error:
        raise DumpFormatError(f"page {title!r}: {error}") from error
