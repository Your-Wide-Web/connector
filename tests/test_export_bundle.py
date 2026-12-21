"""The catalog Sediment reads is a faithful JSON copy of each manifest."""

from pathlib import Path

from scripts.export_bundle import CONNECTORS_DIR, catalog_entry
from sediment_connector import load_manifest

YOUTUBE = CONNECTORS_DIR / "applications" / "youtube" / "manifest.toml"


def test_catalog_entry_carries_what_the_dashboard_and_runtime_need() -> None:
    entry = catalog_entry(load_manifest(YOUTUBE))

    assert entry["id"] == "youtube"
    assert entry["kind"] == "application"
    assert entry["entrypoint"] == "sediment_connector_youtube:YouTubeConnector"
    assert entry["application"] == {
        "network_exits": ["local", "vpn", "proxy"],
        "auto_update": ["yt-dlp", "yt-dlp-ejs"],
    }
    domains = entry["network_domains"]
    assert isinstance(domains, list)
    assert "*.googlevideo.com" in domains


def test_description_files_are_inlined() -> None:
    entry = catalog_entry(load_manifest(YOUTUBE))

    description = entry["description"]
    assert isinstance(description, str)
    assert description.startswith("# YouTube")


def test_every_connector_has_a_catalog_entry() -> None:
    manifests = sorted(Path(CONNECTORS_DIR).glob("*/*/manifest.toml"))

    ids = [catalog_entry(load_manifest(path))["id"] for path in manifests]

    assert set(ids) >= {"youtube", "wikipedia", "website"}


def test_auto_update_packages_include_yt_dlp() -> None:
    from scripts.auto_update_packages import auto_update_packages

    assert {"yt-dlp", "yt-dlp-ejs"} <= set(auto_update_packages())
