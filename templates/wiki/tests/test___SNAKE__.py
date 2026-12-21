import tomllib
from pathlib import Path

import pytest

from sediment_connector import MemoryArchive
from __PACKAGE__ import __CLASS__Connector

MANIFEST = Path(__file__).parent.parent / "manifest.toml"


def test_editions_match_the_manifest() -> None:
    manifest = tomllib.loads(MANIFEST.read_text("utf-8"))

    editions = [edition.id for edition in __CLASS__Connector().editions()]

    assert editions == manifest["wiki"]["editions"]


def test_fetch_rejects_unknown_editions() -> None:
    with pytest.raises(ValueError, match="unknown edition"):
        __CLASS__Connector().fetch("no-such-edition", MemoryArchive())
