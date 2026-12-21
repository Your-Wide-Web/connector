"""The contracts connector authors implement: one abstract base class per source kind.

Sediment instantiates the class named by the manifest's `entrypoint` with no
arguments, inside its sandbox, and calls the methods below. Everything about
running connectors (sandboxing, scheduling, network exits, ingestion) lives
in Sediment, not here.
"""

from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from typing import ClassVar, Final
from urllib.parse import urlsplit

from sediment_connector.app import AppContext, Request, Response
from sediment_connector.archive import Archive
from sediment_connector.kinds import SourceKind

SCOPE_PLACEHOLDER: Final = "to-be-defined"
"""The only scope value accepted for now: the scope format is not specified yet."""


class Connector(ABC):
    """Common base of every connector. Subclass one of the three kind classes instead."""

    kind: ClassVar[SourceKind]
    """The kind of source this connector fetches. Set by the kind base classes."""


class ApplicationConnector(Connector):
    """An application (YouTube, Twitch...): a web app with its own UI that saves items.

    Sediment serves the connector's `ui/` folder and forwards the UI's calls to
    `/apps/<id>/api/...` to `handle`. Saving by URL (`save_item`) is also
    available to Sediment directly. See docs/applications.md.
    """

    kind = SourceKind.APPLICATION

    @abstractmethod
    def accepts(self, url: str) -> bool:
        """Whether `url` points to an item this application can save. Pure: no network."""

    @abstractmethod
    def save_item(self, url: str, archive: Archive) -> None:
        """Fetch the item at `url` and put its content into `archive`, then commit.

        Raises:
            ValueError: If `accepts(url)` is false.
        """

    @abstractmethod
    def handle(self, request: Request, context: AppContext) -> Response:
        """Answer one request of the app's UI. `request.path` starts with `/api/`.

        Called from several threads at once: keep shared state thread-safe.
        Use `context.save_job()` to save items and `context.data_dir` for the
        app's private files.
        """


@dataclass(frozen=True)
class Edition:
    """One edition of a wiki, e.g. English Wikipedia. Each edition is its own `.sediment` file."""

    id: str
    """Stable identifier, unique within the connector, e.g. `en`."""
    name: str
    """Display name, e.g. `English Wikipedia`."""
    language: str
    """Language tag of the content (BCP 47), e.g. `en`."""


class WikiConnector(Connector):
    """A wiki (Wikipedia, Wiktionary...) imported from its official dumps.

    Wikis have no custom UI: their content is shown and searched in Sediment's
    main UI.
    """

    kind = SourceKind.WIKI

    @abstractmethod
    def editions(self) -> Sequence[Edition]:
        """The editions that can be fetched. May use the network if the manifest says `dynamic`."""

    @abstractmethod
    def fetch(self, edition_id: str, archive: Archive) -> None:
        """Fetch the latest dump of an edition and put its pages into `archive`, committing.

        Raises:
            ValueError: If `edition_id` is not one of `editions()`.
        """


@dataclass(frozen=True)
class WebsiteConfig:
    """What the user enters when adding a website. One `.sediment` file per site.

    Validated on construction: raises `ValueError` with a readable message.
    """

    url: str
    """Address of the site, `http` or `https`, without credentials or fragment."""
    scope: str = SCOPE_PLACEHOLDER
    """Which part of the site to copy. Format to be defined; only the placeholder is accepted."""

    def __post_init__(self) -> None:
        parts = urlsplit(self.url)
        if parts.scheme not in {"http", "https"}:
            raise ValueError(f"url must start with http:// or https://, got {self.url!r}")
        if not parts.hostname:
            raise ValueError(f"url has no host: {self.url!r}")
        if parts.username is not None or parts.password is not None:
            # Credentials are personal data and must never reach a .sediment file.
            raise ValueError("url must not contain a user name or password")
        if parts.fragment:
            raise ValueError(f"url must not contain a fragment (#...): {self.url!r}")
        if self.scope != SCOPE_PLACEHOLDER:
            raise ValueError(
                f"scope is not specified yet; the only accepted value is {SCOPE_PLACEHOLDER!r}"
            )

    @property
    def host(self) -> str:
        """Lower-cased host name of the site."""
        return urlsplit(self.url).hostname or ""


class WebsiteConnector(Connector):
    """A copy of a website, kept up to date. Instantiated once per site the user adds."""

    kind = SourceKind.WEBSITE

    @abstractmethod
    def refresh(self, site: WebsiteConfig, archive: Archive) -> None:
        """Crawl `site` within its scope, put new or changed pages, delete removed ones, commit."""
