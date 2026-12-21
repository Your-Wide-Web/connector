"""SDK for Sediment connectors.

Everything a connector needs is importable from here. See docs/concepts.md for
the vocabulary, docs/manifest.md for `manifest.toml` and docs/archive.md for
the save system.
"""

from sediment_connector.app import AppContext, Request, Response, Router
from sediment_connector.archive import (
    Archive,
    ArchiveError,
    BinaryReader,
    JSONValue,
    MemoryArchive,
    MemoryEntry,
    StagingArchive,
    infer_storage_class,
)
from sediment_connector.connector import (
    SCOPE_PLACEHOLDER,
    ApplicationConnector,
    Connector,
    Edition,
    WebsiteConfig,
    WebsiteConnector,
    WikiConnector,
)
from sediment_connector.entrypoint import EntrypointError, load_entrypoint
from sediment_connector.kinds import NetworkExit, SourceKind, StorageClass
from sediment_connector.manifest import (
    Issue,
    Manifest,
    ManifestError,
    Severity,
    check_manifest,
    load_manifest,
    package_name,
)

__all__ = [
    "SCOPE_PLACEHOLDER",
    "AppContext",
    "ApplicationConnector",
    "Archive",
    "ArchiveError",
    "BinaryReader",
    "Connector",
    "Edition",
    "EntrypointError",
    "Issue",
    "JSONValue",
    "Manifest",
    "ManifestError",
    "MemoryArchive",
    "MemoryEntry",
    "NetworkExit",
    "Request",
    "Response",
    "Router",
    "Severity",
    "SourceKind",
    "StagingArchive",
    "StorageClass",
    "WebsiteConfig",
    "WebsiteConnector",
    "WikiConnector",
    "check_manifest",
    "infer_storage_class",
    "load_entrypoint",
    "load_manifest",
    "package_name",
]
