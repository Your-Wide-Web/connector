"""Resolve a manifest's `entrypoint` to the connector class it names."""

import importlib
import inspect

from sediment_connector.connector import (
    ApplicationConnector,
    Connector,
    WebsiteConnector,
    WikiConnector,
)
from sediment_connector.kinds import SourceKind
from sediment_connector.manifest import Manifest

BASE_CLASSES: dict[SourceKind, type[Connector]] = {
    SourceKind.APPLICATION: ApplicationConnector,
    SourceKind.WIKI: WikiConnector,
    SourceKind.WEBSITE: WebsiteConnector,
}
"""The class a connector of each kind must subclass."""


class EntrypointError(ValueError):
    """The entrypoint cannot be imported or does not name a valid connector class."""


def load_entrypoint(manifest: Manifest) -> type[Connector]:
    """Import `manifest.entrypoint` and check it is a concrete subclass of its kind's base class.

    Raises:
        EntrypointError: With a message describing the problem (not the manifest path).
    """
    module_name, _, class_name = manifest.entrypoint.partition(":")
    try:
        module = importlib.import_module(module_name)
    except ImportError as error:
        raise EntrypointError(
            f"cannot import {module_name!r} ({error}); run `just sync`?"
        ) from error
    candidate = getattr(module, class_name, None)
    base = BASE_CLASSES[manifest.kind]
    if not isinstance(candidate, type) or not issubclass(candidate, base):
        raise EntrypointError(f"{manifest.entrypoint!r} is not a {base.__name__} class")
    if inspect.isabstract(candidate):
        missing = ", ".join(sorted(getattr(candidate, "__abstractmethods__", ())))
        raise EntrypointError(f"{class_name} does not implement: {missing}")
    return candidate
