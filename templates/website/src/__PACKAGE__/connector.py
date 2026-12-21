"""Copy __NAME__, a site that needs dedicated handling.

TODO: say why the generic website connector is not enough for this site.
"""

from typing import Final

from sediment_connector import Archive, WebsiteConfig, WebsiteConnector

SITE_URL: Final = "https://example.org/"
"""The only site this connector copies. Keep in sync with website.url in manifest.toml."""


class __CLASS__Connector(WebsiteConnector):
    """Copies __NAME__."""

    def refresh(self, site: WebsiteConfig, archive: Archive) -> None:
        """Crawl the site within its scope into `archive`, then commit."""
        if site.host != WebsiteConfig(url=SITE_URL).host:
            raise ValueError(f"this connector only copies {SITE_URL}, not {site.url}")
        raise NotImplementedError("TODO: implement refresh")
