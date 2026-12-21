import json
from pathlib import Path
from types import TracebackType
from typing import Self

import pytest
import yt_dlp

from sediment_connector import MemoryArchive, StorageClass
from sediment_connector_youtube import YouTubeConnector, video_id
from sediment_connector_youtube.extractor import (
    SAVE_FORMAT_WITH_FFMPEG,
    SAVE_FORMAT_WITHOUT_FFMPEG,
    download_params,
    real_youtube_dl,
)

VIDEO_ID = "dQw4w9WgXcQ"
CANONICAL = f"https://www.youtube.com/watch?v={VIDEO_ID}"
# A documentation address (RFC 5737) standing in for the user's public IP.
USER_IP = "203.0.113.7"


class FakeYoutubeDL:
    """Stands in for yt_dlp.YoutubeDL: writes fake files where yt-dlp would."""

    def __init__(self, params: dict[str, object], *, thumbnail: bool = True) -> None:
        self.params = params
        self.thumbnail = thumbnail
        self.urls: list[str] = []

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        pass

    def extract_info(self, url: str, download: bool = True) -> dict[str, object]:
        assert download
        self.urls.append(url)
        outtmpl = self.params["outtmpl"]
        assert isinstance(outtmpl, dict)
        base = str(outtmpl["default"]).replace("%(id)s", VIDEO_ID)
        video = Path(base.replace("%(ext)s", "mp4"))
        video.write_bytes(b"fake mp4 bytes")
        thumbnails: list[dict[str, object]] = [{"url": "https://i.ytimg.com/vi/x/default.jpg"}]
        if self.thumbnail:
            image = Path(base.replace("%(ext)s", "webp"))
            image.write_bytes(b"fake webp bytes")
            thumbnails.append({"url": "https://i.ytimg.com/vi/x/max.webp", "filepath": str(image)})
        return {
            "id": VIDEO_ID,
            "title": "Never Gonna Give You Up",
            "description": "The official video.",
            "channel": "Rick Astley",
            "timestamp": 256_000_000,
            "upload_date": "19781110",
            "duration": 213,
            "tags": ["music", "80s"],
            "chapters": [{"start_time": 0.0, "end_time": 213.0, "title": "Song", "extra": 1}],
            "ext": "mp4",
            "webpage_url": f"{CANONICAL}&si=tracking",
            "formats": [{"url": f"https://rr1.googlevideo.com/videoplayback?ip={USER_IP}"}],
            "http_headers": {"Cookie": "SID=secret"},
            "thumbnails": thumbnails,
            "requested_downloads": [{"filepath": str(video)}],
        }


class Recorder:
    def __init__(self, *, thumbnail: bool = True) -> None:
        self.thumbnail = thumbnail
        self.instances: list[FakeYoutubeDL] = []

    def __call__(self, params: dict[str, object]) -> FakeYoutubeDL:
        instance = FakeYoutubeDL(params, thumbnail=self.thumbnail)
        self.instances.append(instance)
        return instance


@pytest.mark.parametrize(
    "url",
    [
        f"https://www.youtube.com/watch?v={VIDEO_ID}",
        f"https://youtube.com/watch?v={VIDEO_ID}&t=42s",
        f"https://m.youtube.com/watch?feature=share&v={VIDEO_ID}",
        f"https://youtu.be/{VIDEO_ID}?si=abc",
        f"https://www.youtube.com/shorts/{VIDEO_ID}",
        f"https://www.youtube.com/embed/{VIDEO_ID}",
        f"http://WWW.YOUTUBE.COM/watch?v={VIDEO_ID}",
    ],
)
def test_extracts_the_video_id_from_video_urls(url: str) -> None:
    assert video_id(url) == VIDEO_ID
    assert YouTubeConnector(Recorder()).accepts(url)


@pytest.mark.parametrize(
    "url",
    [
        "https://www.youtube.com/",
        "https://www.youtube.com/@channel",
        "https://www.youtube.com/watch?v=short",
        "https://www.youtube.com/playlist?list=PL123",
        f"https://evil.example/watch?v={VIDEO_ID}",
        f"https://youtube.com.evil.example/watch?v={VIDEO_ID}",
        f"ftp://youtu.be/{VIDEO_ID}",
        "not a url",
    ],
)
def test_rejects_urls_that_are_not_videos(url: str) -> None:
    assert video_id(url) is None
    assert not YouTubeConnector(Recorder()).accepts(url)


def test_saves_video_metadata_and_thumbnail_then_commits() -> None:
    recorder = Recorder()
    archive = MemoryArchive()

    YouTubeConnector(recorder).save_item(f"https://youtu.be/{VIDEO_ID}?si=tracking", archive)

    assert recorder.instances[0].urls == [CANONICAL]
    assert archive.commits == 1
    entries = archive.committed
    assert set(entries) == {CANONICAL, f"{CANONICAL}#info.json", f"{CANONICAL}#thumbnail"}

    video = entries[CANONICAL]
    assert video.data == b"fake mp4 bytes"
    assert video.mime == "video/mp4"
    assert video.storage_class is StorageClass.RAW_SEEKABLE
    assert video.timestamp == "1978-02-10T23:06:40Z"
    assert video.metadata == {
        "title": "Never Gonna Give You Up",
        "channel": "Rick Astley",
        "duration": 213,
        "info": f"{CANONICAL}#info.json",
        "thumbnail": f"{CANONICAL}#thumbnail",
    }

    thumbnail = entries[f"{CANONICAL}#thumbnail"]
    assert thumbnail.data == b"fake webp bytes"
    assert thumbnail.mime == "image/webp"
    assert thumbnail.storage_class is StorageClass.MEDIA

    info = entries[f"{CANONICAL}#info.json"]
    assert info.mime == "application/json"
    assert info.storage_class is StorageClass.TEXT
    assert json.loads(info.data) == {
        "id": VIDEO_ID,
        "title": "Never Gonna Give You Up",
        "description": "The official video.",
        "channel": "Rick Astley",
        "timestamp": 256_000_000,
        "upload_date": "19781110",
        "duration": 213,
        "tags": ["music", "80s"],
        "chapters": [{"start_time": 0.0, "end_time": 213.0, "title": "Song"}],
        "ext": "mp4",
        "webpage_url": CANONICAL,
    }


def test_never_archives_the_users_ip_headers_or_cookies() -> None:
    archive = MemoryArchive()

    YouTubeConnector(Recorder()).save_item(CANONICAL, archive)

    everything = b"".join(
        entry.data + json.dumps(entry.metadata).encode() for entry in archive.committed.values()
    )
    for secret in (USER_IP.encode(), b"SID=secret", b"googlevideo", b"si=tracking"):
        assert secret not in everything


def test_saves_without_thumbnail_when_none_was_written() -> None:
    archive = MemoryArchive()

    YouTubeConnector(Recorder(thumbnail=False)).save_item(CANONICAL, archive)

    assert set(archive.committed) == {CANONICAL, f"{CANONICAL}#info.json"}
    assert archive.committed[CANONICAL].metadata == {
        "title": "Never Gonna Give You Up",
        "channel": "Rick Astley",
        "duration": 213,
        "info": f"{CANONICAL}#info.json",
        "thumbnail": None,
    }


def test_refuses_urls_it_does_not_accept() -> None:
    archive = MemoryArchive()

    with pytest.raises(ValueError, match="not a YouTube video URL"):
        YouTubeConnector(Recorder()).save_item("https://example.org/", archive)
    assert archive.commits == 0


def test_fails_without_committing_when_yt_dlp_returns_nothing() -> None:
    class Empty(FakeYoutubeDL):
        def extract_info(self, url: str, download: bool = True) -> dict[str, object]:
            return {}

    archive = MemoryArchive()

    with pytest.raises(RuntimeError, match="no information"):
        YouTubeConnector(lambda params: Empty(params)).save_item(CANONICAL, archive)
    assert archive.commits == 0


def test_download_params_avoid_playlists_caches_and_credentials(tmp_path: Path) -> None:
    params = download_params(tmp_path, ffmpeg=False)

    assert params["format"] == SAVE_FORMAT_WITHOUT_FFMPEG
    assert "merge_output_format" not in params
    assert params["noplaylist"] is True
    assert params["cachedir"] is False
    assert params["outtmpl"] == {"default": f"{tmp_path}/%(id)s.%(ext)s"}
    assert not {"cookiefile", "cookiesfrombrowser", "username", "password"} & set(params)


def test_default_factory_builds_a_real_yt_dlp_instance(tmp_path: Path) -> None:
    with real_youtube_dl(download_params(tmp_path, ffmpeg=False)) as downloader:
        assert isinstance(downloader, yt_dlp.YoutubeDL)


def test_download_params_merge_to_browser_friendly_mp4_with_ffmpeg(tmp_path: Path) -> None:
    params = download_params(tmp_path, ffmpeg=True)

    assert params["format"] == SAVE_FORMAT_WITH_FFMPEG
    assert params["merge_output_format"] == "mp4"
    assert "avc1" in str(params["format"])
