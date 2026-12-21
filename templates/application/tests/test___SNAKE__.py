from pathlib import Path

import pytest

from sediment_connector import AppContext, MemoryArchive, Request
from __PACKAGE__ import __CLASS__Connector


def test_accepts_urls_of_the_site() -> None:
    assert __CLASS__Connector().accepts("https://example.org/item/1")


def test_rejects_urls_of_other_sites() -> None:
    assert not __CLASS__Connector().accepts("https://other.example/item/1")


def test_save_item_rejects_urls_it_does_not_accept() -> None:
    with pytest.raises(ValueError, match="not a"):
        __CLASS__Connector().save_item("https://other.example/", MemoryArchive())


def test_health_route_answers_ok(tmp_path: Path) -> None:
    context = AppContext(tmp_path / "data", tmp_path / "staging")

    response = __CLASS__Connector().handle(Request.from_target("GET", "/api/health"), context)

    assert response.status == 200
    assert response.body == b'{"status": "ok"}'
