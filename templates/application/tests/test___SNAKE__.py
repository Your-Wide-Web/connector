import pytest

from sediment_connector import MemoryArchive
from __PACKAGE__ import __CLASS__Connector


def test_accepts_urls_of_the_site() -> None:
    assert __CLASS__Connector().accepts("https://example.org/item/1")


def test_rejects_urls_of_other_sites() -> None:
    assert not __CLASS__Connector().accepts("https://other.example/item/1")


def test_save_item_rejects_urls_it_does_not_accept() -> None:
    with pytest.raises(ValueError, match="not a"):
        __CLASS__Connector().save_item("https://other.example/", MemoryArchive())
