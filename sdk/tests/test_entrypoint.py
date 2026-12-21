import sys
import types
from collections.abc import Iterator, Sequence
from pathlib import Path

import pytest

from sediment_connector import (
    Archive,
    Edition,
    EntrypointError,
    Manifest,
    SourceKind,
    WikiConnector,
    load_entrypoint,
)


class GoodWiki(WikiConnector):
    def editions(self) -> Sequence[Edition]:
        return ()

    def fetch(self, edition_id: str, archive: Archive) -> None:
        raise ValueError(edition_id)


class AbstractWiki(WikiConnector):
    def editions(self) -> Sequence[Edition]:
        return ()


@pytest.fixture
def fake_package() -> Iterator[str]:
    name = "sediment_connector_fake"
    module = types.ModuleType(name)
    module.GoodWiki = GoodWiki  # type: ignore[attr-defined]
    module.AbstractWiki = AbstractWiki  # type: ignore[attr-defined]
    module.NotAClass = 3  # type: ignore[attr-defined]
    sys.modules[name] = module
    yield name
    del sys.modules[name]


def manifest(entrypoint: str, kind: SourceKind = SourceKind.WIKI) -> Manifest:
    return Manifest(
        path=Path("fake/manifest.toml"),
        id="fake",
        name="Fake",
        kind=kind,
        version="0.1.0",
        summary="",
        description="",
        authors=(),
        license="TODO",
        homepage="",
        repository=None,
        icon="",
        entrypoint=entrypoint,
        categories=(),
        tags=(),
        languages=(),
        min_sediment_version="0.1.0",
        storage_classes=(),
        network_domains=(),
        application=None,
        wiki=None,
        website=None,
    )


def test_resolves_a_concrete_class_of_the_right_kind(fake_package: str) -> None:
    assert load_entrypoint(manifest(f"{fake_package}:GoodWiki")) is GoodWiki


def test_rejects_a_class_of_another_kind(fake_package: str) -> None:
    with pytest.raises(EntrypointError, match="is not a ApplicationConnector class"):
        load_entrypoint(manifest(f"{fake_package}:GoodWiki", SourceKind.APPLICATION))


def test_rejects_missing_or_non_class_attributes(fake_package: str) -> None:
    for name in ("Missing", "NotAClass"):
        with pytest.raises(EntrypointError, match="is not a WikiConnector class"):
            load_entrypoint(manifest(f"{fake_package}:{name}"))


def test_names_unimplemented_methods(fake_package: str) -> None:
    with pytest.raises(EntrypointError, match="does not implement: fetch"):
        load_entrypoint(manifest(f"{fake_package}:AbstractWiki"))


def test_reports_import_failures() -> None:
    with pytest.raises(EntrypointError, match="cannot import 'sediment_connector_nope'"):
        load_entrypoint(manifest("sediment_connector_nope:X"))
