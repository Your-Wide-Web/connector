from collections.abc import Sequence

import pytest

from sediment_connector import (
    SCOPE_PLACEHOLDER,
    Archive,
    Edition,
    SourceKind,
    WebsiteConfig,
    WikiConnector,
)


def test_kind_base_classes_set_their_kind() -> None:
    assert WikiConnector.kind is SourceKind.WIKI


def test_a_connector_missing_a_method_cannot_be_instantiated() -> None:
    class Incomplete(WikiConnector):
        def editions(self) -> Sequence[Edition]:
            return ()

    with pytest.raises(TypeError, match="fetch"):
        Incomplete()  # type: ignore[abstract]


def test_a_complete_connector_can_be_instantiated() -> None:
    class Complete(WikiConnector):
        def editions(self) -> Sequence[Edition]:
            return (Edition(id="en", name="English", language="en"),)

        def fetch(self, edition_id: str, archive: Archive) -> None:
            archive.commit()

    assert Complete().editions()[0].id == "en"


def test_website_config_accepts_a_plain_url() -> None:
    site = WebsiteConfig(url="https://Blog.Example.org/posts/")

    assert site.scope == SCOPE_PLACEHOLDER
    assert site.host == "blog.example.org"


@pytest.mark.parametrize(
    ("url", "problem"),
    [
        ("ftp://example.org/", "http:// or https://"),
        ("example.org", "http:// or https://"),
        ("https:///path", "no host"),
        ("https://user:secret@example.org/", "user name or password"),
        ("https://example.org/#top", "fragment"),
    ],
)
def test_website_config_rejects_bad_urls(url: str, problem: str) -> None:
    with pytest.raises(ValueError, match=problem):
        WebsiteConfig(url=url)


def test_website_config_only_accepts_the_scope_placeholder() -> None:
    with pytest.raises(ValueError, match="scope is not specified yet"):
        WebsiteConfig(url="https://example.org/", scope="/blog/*")
