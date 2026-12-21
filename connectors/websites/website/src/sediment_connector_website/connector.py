"""Generic website connector: one instance per site the user adds.

The site address and scope come from the user, as a `WebsiteConfig`. Crawling
is not implemented yet: the maintainer will specify scope and crawling
behavior later. What exists is the contract and the helpers below.
"""

from urllib.parse import urlsplit

from sediment_connector import Archive, WebsiteConfig, WebsiteConnector


def is_same_site(site: WebsiteConfig, url: str) -> bool:
    """Whether `url` is on the configured site (same host, http or https)."""
    parts = urlsplit(url)
    return parts.scheme in {"http", "https"} and (parts.hostname or "") == site.host


class GenericWebsiteConnector(WebsiteConnector):
    """Copies any website within a scope. Not implemented yet."""

    def refresh(self, site: WebsiteConfig, archive: Archive) -> None:
        """Not implemented yet: crawling and scope rules will be specified later."""
        raise NotImplementedError(
            "website crawling is not implemented yet; see connectors/websites/website/README.md"
        )
