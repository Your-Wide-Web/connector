"""Enumerations shared by manifests, connectors and archives."""

from enum import StrEnum


class SourceKind(StrEnum):
    """The three kinds of sources. See docs/concepts.md."""

    APPLICATION = "application"
    """A full application with its own UI, running in its own sandbox (e.g. YouTube)."""

    WIKI = "wiki"
    """A wiki imported from its official dumps, shown in Sediment's main UI (e.g. Wikipedia)."""

    WEBSITE = "website"
    """A full or partial, auto-updating copy of any website."""

    @property
    def folder(self) -> str:
        """Name of the folder under `connectors/` that holds connectors of this kind."""
        return f"{self.value}s"


class StorageClass(StrEnum):
    """How the `.sediment` format stores an entry. See docs/archive.md."""

    TEXT = "text"
    """Textual content (HTML, wikitext, JSON): compressed and full-text indexed."""

    MEDIA = "media"
    """Already-compressed binaries (images, fonts, archives): stored as-is, read whole."""

    RAW_SEEKABLE = "raw-seekable"
    """Video and audio: stored uncompressed in aligned blocks, read by byte range."""


class NetworkExit(StrEnum):
    """Where an application's traffic leaves the appliance. The user picks one per app."""

    LOCAL = "local"
    """Directly through the home connection."""

    VPN = "vpn"
    """Through a VPN tunnel configured in Sediment."""

    PROXY = "proxy"
    """Through a proxy configured in Sediment."""
