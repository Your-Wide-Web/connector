import bz2
import io
import tomllib
from datetime import UTC, datetime
from pathlib import Path

import pytest

from sediment_connector import MemoryArchive, StorageClass
from sediment_connector_wikipedia import WikipediaConnector, connector
from sediment_connector_wikipedia.dumps import (
    DumpFormatError,
    database_name,
    dump_url,
    page_url,
    parse_pages,
)

MANIFEST = Path(__file__).parent.parent / "manifest.toml"

DUMP = """\
<mediawiki xmlns="http://www.mediawiki.org/xml/export-0.11/" version="0.11" xml:lang="en">
  <siteinfo><sitename>Wikipedia</sitename></siteinfo>
  <page>
    <title>Albert Einstein</title>
    <ns>0</ns>
    <id>736</id>
    <revision>
      <id>1234</id>
      <timestamp>2024-03-14T12:00:00Z</timestamp>
      <contributor><username>SecretEditor</username><id>99</id></contributor>
      <comment>typo</comment>
      <text bytes="40" xml:space="preserve">'''Albert Einstein''' was a physicist. Été.</text>
    </revision>
  </page>
  <page>
    <title>Einstein</title>
    <ns>0</ns>
    <id>737</id>
    <redirect title="Albert Einstein" />
    <revision>
      <id>1235</id>
      <timestamp>2023-01-01T00:00:00Z</timestamp>
      <contributor><ip>198.51.100.4</ip></contributor>
      <text xml:space="preserve">#REDIRECT [[Albert Einstein]]</text>
    </revision>
  </page>
  <page>
    <title>Talk:Albert Einstein</title>
    <ns>1</ns>
    <id>738</id>
    <revision>
      <id>1236</id>
      <timestamp>2023-01-01T00:00:00Z</timestamp>
      <text xml:space="preserve">Discussion.</text>
    </revision>
  </page>
</mediawiki>
"""


class FakeTransport:
    """Serves a bz2-compressed dump from memory and records requested URLs."""

    def __init__(self, xml: str) -> None:
        self.urls: list[str] = []
        self.responses: list[io.BytesIO] = []
        self.payload = bz2.compress(xml.encode("utf-8"))

    def __call__(self, url: str) -> io.BytesIO:
        self.urls.append(url)
        response = io.BytesIO(self.payload)
        self.responses.append(response)
        return response


def test_database_names() -> None:
    assert database_name("en") == "enwiki"
    assert database_name("zh-yue") == "zh_yuewiki"


def test_latest_dump_url() -> None:
    assert dump_url("fr") == (
        "https://dumps.wikimedia.org/frwiki/latest/frwiki-latest-pages-articles-multistream.xml.bz2"
    )


def test_dated_dump_url_with_another_file() -> None:
    assert dump_url("de", "20241201", "abstract.xml.gz") == (
        "https://dumps.wikimedia.org/dewiki/20241201/dewiki-20241201-abstract.xml.gz"
    )


@pytest.mark.parametrize("date", ["2024-12-01", "20241301", "yesterday"])
def test_rejects_bad_dump_dates(date: str) -> None:
    with pytest.raises(ValueError):
        dump_url("en", date)


@pytest.mark.parametrize("edition_id", ["", "EN", "en/../x", "e"])
def test_rejects_bad_edition_ids(edition_id: str) -> None:
    with pytest.raises(ValueError, match="edition id"):
        dump_url(edition_id)


def test_page_url_uses_underscores_and_percent_encoding() -> None:
    assert page_url("fr", "Été indien") == "https://fr.wikipedia.org/wiki/%C3%89t%C3%A9_indien"


def test_editions_match_the_manifest() -> None:
    manifest = tomllib.loads(MANIFEST.read_text("utf-8"))
    editions = WikipediaConnector().editions()

    assert [edition.id for edition in editions] == manifest["wiki"]["editions"]
    assert sorted({edition.language for edition in editions}) == sorted(manifest["languages"])


def test_parses_pages_without_contributors() -> None:
    pages = list(parse_pages(io.BytesIO(DUMP.encode("utf-8"))))

    assert [page.title for page in pages] == [
        "Albert Einstein",
        "Einstein",
        "Talk:Albert Einstein",
    ]
    first = pages[0]
    assert first.namespace == 0
    assert first.page_id == 736
    assert first.revision_id == 1234
    assert first.timestamp == datetime(2024, 3, 14, 12, tzinfo=UTC)
    assert first.text == "'''Albert Einstein''' was a physicist. Été."
    assert first.redirect is None
    assert pages[1].redirect == "Albert Einstein"


def test_malformed_pages_raise_a_format_error() -> None:
    broken = DUMP.replace("<id>1234</id>", "<id>x</id>")

    with pytest.raises(DumpFormatError, match="Albert Einstein"):
        list(parse_pages(io.BytesIO(broken.encode("utf-8"))))


def test_fetch_streams_articles_into_the_archive() -> None:
    transport = FakeTransport(DUMP)
    archive = MemoryArchive()

    WikipediaConnector(transport).fetch("en", archive)

    assert transport.urls == [dump_url("en")]
    assert transport.responses[0].closed
    assert set(archive.committed) == {"Albert Einstein", "Einstein"}
    article = archive.committed["Albert Einstein"]
    assert article.data == "'''Albert Einstein''' was a physicist. Été.".encode()
    assert article.mime == "text/x-wiki; charset=utf-8"
    assert article.storage_class is StorageClass.TEXT
    assert article.timestamp == "2024-03-14T12:00:00Z"
    assert article.metadata == {
        "url": "https://en.wikipedia.org/wiki/Albert_Einstein",
        "page_id": 736,
        "revision_id": 1234,
        "redirect": None,
    }
    assert archive.committed["Einstein"].metadata == {
        "url": "https://en.wikipedia.org/wiki/Einstein",
        "page_id": 737,
        "revision_id": 1235,
        "redirect": "Albert Einstein",
    }


def test_fetch_never_archives_contributors() -> None:
    archive = MemoryArchive()

    WikipediaConnector(FakeTransport(DUMP)).fetch("en", archive)

    for entry in archive.committed.values():
        assert b"SecretEditor" not in entry.data and "SecretEditor" not in str(entry.metadata)
        assert b"198.51.100.4" not in entry.data and "198.51.100.4" not in str(entry.metadata)


def test_fetch_commits_periodically(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(connector, "COMMIT_EVERY", 1)
    archive = MemoryArchive()

    WikipediaConnector(FakeTransport(DUMP)).fetch("en", archive)

    assert archive.commits == 3  # after each of the two articles, then at the end


def test_fetch_rejects_unknown_editions() -> None:
    transport = FakeTransport(DUMP)

    with pytest.raises(ValueError, match="unknown Wikipedia edition 'xx'"):
        WikipediaConnector(transport).fetch("xx", MemoryArchive())
    assert transport.urls == []


def test_default_opener_is_blocked_offline() -> None:
    with pytest.raises(RuntimeError, match="must not use the network"):
        WikipediaConnector().fetch("en", MemoryArchive())
