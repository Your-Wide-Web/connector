import pytest

from sediment_connector import MemoryArchive, WebsiteConfig
from sediment_connector_website import GenericWebsiteConnector, is_same_site

SITE = WebsiteConfig(url="https://blog.example.org/")


@pytest.mark.parametrize(
    "url",
    [
        "https://blog.example.org/",
        "http://BLOG.example.org/2024/post?x=1",
        "https://blog.example.org",
    ],
)
def test_urls_on_the_same_host_are_on_the_site(url: str) -> None:
    assert is_same_site(SITE, url)


@pytest.mark.parametrize(
    "url",
    [
        "https://example.org/",
        "https://other.blog.example.org/",
        "https://blog.example.org.evil.example/",
        "ftp://blog.example.org/",
        "/relative/path",
    ],
)
def test_other_hosts_and_schemes_are_not_on_the_site(url: str) -> None:
    assert not is_same_site(SITE, url)


def test_refresh_is_not_implemented_yet_and_writes_nothing() -> None:
    archive = MemoryArchive()

    with pytest.raises(NotImplementedError, match="not implemented yet"):
        GenericWebsiteConnector().refresh(SITE, archive)
    assert archive.entries == {} and archive.commits == 0
