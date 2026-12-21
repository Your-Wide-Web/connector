"""The YouTube app API, driven like Sediment does, with fake yt-dlp and fake network."""

import json
from collections.abc import Mapping
from pathlib import Path
from types import TracebackType
from typing import ClassVar, Self

import pytest
import yt_dlp

from sediment_connector import AppContext, Request, Response
from sediment_connector_youtube import YouTubeConnector
from sediment_connector_youtube.extractor import STREAM_FORMAT

VIDEO_ID = "dQw4w9WgXcQ"
OTHER_ID = "9bZkp7q19f0"
CANONICAL = f"https://www.youtube.com/watch?v={VIDEO_ID}"
USER_IP = "203.0.113.7"
STREAM_URL = f"https://rr1.googlevideo.com/videoplayback?ip={USER_IP}&expire=9999999999"


class FakeYoutubeDL:
    """Answers like yt-dlp depending on the options it was created with."""

    calls: ClassVar[list[tuple[str, dict[str, object]]]] = []

    def __init__(self, params: dict[str, object]) -> None:
        self.params = params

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
        FakeYoutubeDL.calls.append((url, self.params))
        if url.startswith("ytsearch"):
            return {
                "entries": [
                    {
                        "id": VIDEO_ID,
                        "title": "Never Gonna Give You Up",
                        "channel": "Rick Astley",
                        "duration": 213,
                        "view_count": 1_000,
                        "url": STREAM_URL,
                    },
                    {"id": "not-an-id", "title": "ignored"},
                    {"id": OTHER_ID, "title": "Gangnam Style", "uploader": "officialpsy"},
                ]
            }
        if self.params.get("format") == STREAM_FORMAT:
            return {"id": VIDEO_ID, "url": STREAM_URL, "http_headers": {"User-Agent": "UA"}}
        if download:
            return self._download()
        return {
            "id": VIDEO_ID,
            "title": "Never Gonna Give You Up",
            "duration": 213,
            "formats": [{"url": STREAM_URL}],
            "http_headers": {"Cookie": "SID=secret"},
        }

    def _download(self) -> dict[str, object]:
        outtmpl = self.params["outtmpl"]
        assert isinstance(outtmpl, dict)
        base = str(outtmpl["default"]).replace("%(id)s", VIDEO_ID)
        video = Path(base.replace("%(ext)s", "mp4"))
        video.write_bytes(b"fake mp4 bytes")
        hooks = self.params.get("progress_hooks")
        assert isinstance(hooks, list)
        for hook in hooks:
            hook({"status": "downloading", "downloaded_bytes": 5, "total_bytes": 10})
        return {
            "id": VIDEO_ID,
            "title": "Never Gonna Give You Up",
            "channel": "Rick Astley",
            "duration": 213,
            "requested_downloads": [{"filepath": str(video)}],
            "thumbnails": [],
        }


class FakeUpstream:
    def __init__(self, status: int, headers: Mapping[str, str], body: bytes) -> None:
        self.status = status
        self.headers = dict(headers)
        self._body = body
        self.closed = False

    def read(self, size: int = -1, /) -> bytes:
        chunk, self._body = (
            (self._body, b"") if size < 0 else (self._body[:size], self._body[size:])
        )
        return chunk

    def close(self) -> None:
        self.closed = True


class FakeFetch:
    def __init__(self, statuses: list[int] | None = None) -> None:
        self.requests: list[tuple[str, dict[str, str]]] = []
        self.statuses = statuses or []

    def __call__(self, url: str, headers: Mapping[str, str]) -> FakeUpstream:
        self.requests.append((url, dict(headers)))
        status = self.statuses.pop(0) if self.statuses else None
        if "ytimg.com" in url:
            return FakeUpstream(status or 200, {"Content-Type": "image/jpeg"}, b"jpeg")
        return FakeUpstream(
            status or 206,
            {
                "Content-Type": "video/mp4",
                "Content-Range": "bytes 0-3/100",
                "Content-Length": "4",
                "Set-Cookie": "upstream=secret",
            },
            b"mp4!",
        )


@pytest.fixture(autouse=True)
def _reset_calls() -> None:
    FakeYoutubeDL.calls = []


@pytest.fixture
def context(tmp_path: Path) -> AppContext:
    return AppContext(tmp_path / "data", tmp_path / "staging")


def app(fetch: FakeFetch | None = None) -> YouTubeConnector:
    return YouTubeConnector(FakeYoutubeDL, fetch or FakeFetch(), ffmpeg=False)


def get(
    connector: YouTubeConnector,
    context: AppContext,
    target: str,
    method: str = "GET",
    headers: Mapping[str, str] | None = None,
) -> Response:
    return connector.handle(Request.from_target(method, target, headers), context)


def body_json(response: Response) -> object:
    assert isinstance(response.body, bytes)
    return json.loads(response.body)


def body_bytes(response: Response) -> bytes:
    return response.body if isinstance(response.body, bytes) else b"".join(response.body)


def test_health_reports_tool_versions(context: AppContext) -> None:
    response = get(app(), context, "/api/health")

    assert response.status == 200
    health = body_json(response)
    assert isinstance(health, dict)
    assert health["status"] == "ok"
    assert health["yt_dlp"] == yt_dlp.version.__version__
    assert health["ffmpeg"] is False


def test_search_returns_only_public_fields_of_valid_videos(context: AppContext) -> None:
    response = get(app(), context, "/api/search?q=rick+astley")

    assert response.status == 200
    assert body_json(response) == {
        "results": [
            {
                "id": VIDEO_ID,
                "title": "Never Gonna Give You Up",
                "channel": "Rick Astley",
                "duration": 213.0,
                "view_count": 1000,
            },
            {
                "id": OTHER_ID,
                "title": "Gangnam Style",
                "channel": "officialpsy",
                "duration": None,
                "view_count": None,
            },
        ]
    }
    assert FakeYoutubeDL.calls[0][0] == "ytsearch24:rick astley"
    assert FakeYoutubeDL.calls[0][1]["extract_flat"] == "in_playlist"


@pytest.mark.parametrize("target", ["/api/search", "/api/search?q=", "/api/search?q=" + "x" * 201])
def test_search_rejects_missing_or_huge_queries(context: AppContext, target: str) -> None:
    assert get(app(), context, target).status == 400


def test_details_never_expose_stream_urls_or_headers(context: AppContext) -> None:
    response = get(app(), context, f"/api/videos/{VIDEO_ID}")

    assert response.status == 200
    text = body_bytes(response).decode()
    assert "Never Gonna Give You Up" in text
    assert USER_IP not in text
    assert "secret" not in text


@pytest.mark.parametrize("path", ["", "/stream", "/thumbnail", "/save"])
def test_rejects_malformed_video_ids(context: AppContext, path: str) -> None:
    method = "POST" if path == "/save" else "GET"
    assert get(app(), context, f"/api/videos/bad$id{path}", method).status in (400, 404)


def test_stream_proxies_range_requests_without_leaking_upstream_details(
    context: AppContext,
) -> None:
    fetch = FakeFetch()

    response = get(
        app(fetch), context, f"/api/videos/{VIDEO_ID}/stream", headers={"Range": "bytes=0-3"}
    )

    assert response.status == 206
    assert body_bytes(response) == b"mp4!"
    assert response.headers["Content-Range"] == "bytes 0-3/100"
    assert response.headers["Accept-Ranges"] == "bytes"
    assert "Set-Cookie" not in response.headers
    url, headers = fetch.requests[0]
    assert url == STREAM_URL
    assert headers == {"User-Agent": "UA", "Range": "bytes=0-3"}


def test_stream_url_is_resolved_once_and_reused(context: AppContext) -> None:
    connector = app()

    get(connector, context, f"/api/videos/{VIDEO_ID}/stream")
    get(connector, context, f"/api/videos/{VIDEO_ID}/stream")

    resolutions = [c for c in FakeYoutubeDL.calls if c[1].get("format") == STREAM_FORMAT]
    assert len(resolutions) == 1


def test_stream_resolves_again_when_the_url_was_rejected(context: AppContext) -> None:
    fetch = FakeFetch(statuses=[403])

    response = get(app(fetch), context, f"/api/videos/{VIDEO_ID}/stream")

    assert response.status == 206
    assert len(fetch.requests) == 2


def test_thumbnails_are_proxied_and_cached(context: AppContext) -> None:
    fetch = FakeFetch()
    connector = app(fetch)

    first = get(connector, context, f"/api/videos/{VIDEO_ID}/thumbnail")
    second = get(connector, context, f"/api/videos/{VIDEO_ID}/thumbnail")

    assert body_bytes(first) == body_bytes(second) == b"jpeg"
    assert first.headers["Content-Type"] == "image/jpeg"
    assert len(fetch.requests) == 1
    assert fetch.requests[0][0] == f"https://i.ytimg.com/vi/{VIDEO_ID}/hqdefault.jpg"


def test_saving_runs_in_the_background_and_hands_the_job_to_sediment(
    context: AppContext,
) -> None:
    connector = app()

    response = get(connector, context, f"/api/videos/{VIDEO_ID}/save", "POST")
    connector.wait_for_saves(timeout=10)

    assert response.status == 202
    assert body_json(response) == {
        "id": 1,
        "video": VIDEO_ID,
        "state": "queued",
        "progress": 0.0,
        "error": None,
    }
    jobs = body_json(get(connector, context, "/api/jobs"))
    assert jobs == {
        "jobs": [{"id": 1, "video": VIDEO_ID, "state": "done", "progress": 1.0, "error": None}]
    }
    [outbox] = context.outbox()
    records = [json.loads(line) for line in (outbox / "entries.jsonl").read_text().splitlines()]
    puts = {record["key"] for record in records if record["op"] == "put"}
    assert puts == {CANONICAL, f"{CANONICAL}#info.json"}
    assert records[-1] == {"op": "commit"}
    assert not list((context.staging_dir / "work").iterdir())


def test_a_failed_save_is_reported_and_leaves_nothing_behind(context: AppContext) -> None:
    class Broken(FakeYoutubeDL):
        def extract_info(self, url: str, download: bool = True) -> dict[str, object]:
            raise yt_dlp.utils.DownloadError("ERROR: [youtube] Video unavailable")

    connector = YouTubeConnector(Broken, FakeFetch(), ffmpeg=False)

    get(connector, context, f"/api/videos/{VIDEO_ID}/save", "POST")
    connector.wait_for_saves(timeout=10)

    jobs = body_json(get(connector, context, "/api/jobs"))
    assert isinstance(jobs, dict)
    [job] = jobs["jobs"]
    assert job["state"] == "failed"
    assert job["error"] == "[youtube] Video unavailable"
    assert context.outbox() == []
    assert not list((context.staging_dir / "work").iterdir())


def test_yt_dlp_errors_become_bad_gateway(context: AppContext) -> None:
    class Broken(FakeYoutubeDL):
        def extract_info(self, url: str, download: bool = True) -> dict[str, object]:
            raise yt_dlp.utils.DownloadError("ERROR: Sign in to confirm your age")

    response = get(YouTubeConnector(Broken, FakeFetch()), context, f"/api/videos/{VIDEO_ID}")

    assert response.status == 502
    assert body_json(response) == {"error": "Sign in to confirm your age"}


def test_network_failures_become_service_unavailable(context: AppContext) -> None:
    class Offline(FakeYoutubeDL):
        def extract_info(self, url: str, download: bool = True) -> dict[str, object]:
            raise OSError("network is unreachable")

    response = get(YouTubeConnector(Offline, FakeFetch()), context, "/api/search?q=x")

    assert response.status == 503


def test_unknown_routes_and_methods(context: AppContext) -> None:
    assert get(app(), context, "/api/nope").status == 404
    assert get(app(), context, "/api/search?q=x", "DELETE").status == 405
