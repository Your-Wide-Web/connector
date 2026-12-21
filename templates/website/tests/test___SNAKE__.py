import tomllib
from pathlib import Path

import pytest

from sediment_connector import MemoryArchive, WebsiteConfig
from __PACKAGE__ import __CLASS__Connector
from __PACKAGE__.connector import SITE_URL

MANIFEST = Path(__file__).parent.parent / "manifest.toml"


def test_site_url_matches_the_manifest() -> None:
    assert tomllib.loads(MANIFEST.read_text("utf-8"))["website"]["url"] == SITE_URL


def test_refresh_rejects_other_sites() -> None:
    other = WebsiteConfig(url="https://other.example/")

    with pytest.raises(ValueError, match="only copies"):
        __CLASS__Connector().refresh(other, MemoryArchive())
