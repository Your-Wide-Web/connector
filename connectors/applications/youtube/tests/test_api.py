"""The YouTube app API, driven like Sediment does, with a fake yt-dlp and a fake network.

The fake network serves made-up YouTube pages (`youtube_data.py`), API
answers, images and streams; nothing here touches the real network.
"""

import json
from collections.abc import Mapping
from pathlib import Path
from types import TracebackType
from typing import Any, ClassVar, Self
from urllib.parse import parse_qs, quote, urlsplit

import pytest
import youtube_data as yt
import yt_dlp

from sediment_connector import AppContext, Request, Response
from sediment_connector_youtube import YouTubeConnector
from sediment_connector_youtube.connector import friendly_error

VIDEO_ID = yt.VIDEO
CANONICAL = f"https://www.youtube.com/watch?v={VIDEO_ID}"
USER_IP = "203.0.113.7"


def stream_url(itag: str) -> str:
    return f"https://rr1.googlevideo.com/videoplayback?itag={itag}&ip={USER_IP}&expire=9999999999"


CAPTION_URL = f"https://www.youtube.com/api/timedtext?v={VIDEO_ID}&ip={USER_IP}"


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
        if download:
            return self._download()
        return {
            "id": VIDEO_ID,
            "title": "Never Gonna Give You Up",
            "duration": 213,
            "view_count": 1234,
            "http_headers": {"User-Agent": "UA", "Cookie": "SID=secret"},
            "formats": [
                {"format_id": "sb0", "protocol": "mhtml", "url": "https://i.ytimg.com/sb/x"},
                {
                    "format_id": "18",
                    "protocol": "https",
                    "ext": "mp4",
                    "vcodec": "avc1.42001E",
                    "acodec": "mp4a.40.2",
                    "height": 360,
                    "url": stream_url("18"),
                },
                {
                    "format_id": "137",
                    "protocol": "https",
                    "ext": "mp4",
                    "container": "mp4_dash",
                    "vcodec": "avc1.640028",
                    "acodec": "none",
                    "height": 1080,
                    "fps": 25,
                    "tbr": 1990.6,
                    "filesize": 742322963,
                    "url": stream_url("137"),
                },
                {
                    "format_id": "140",
                    "protocol": "https",
                    "ext": "m4a",
                    "container": "m4a_dash",
                    "vcodec": "none",
                    "acodec": "mp4a.40.2",
                    "language": "en",
                    "language_preference": 10,
                    "url": stream_url("140"),
                },
                {
                    "format_id": "140-drc",
                    "protocol": "https",
                    "ext": "m4a",
                    "container": "m4a_dash",
                    "vcodec": "none",
                    "acodec": "mp4a.40.2",
                    "url": stream_url("140-drc"),
                },
                {
                    "format_id": "251",
                    "protocol": "https",
                    "ext": "webm",
                    "container": "webm_dash",
                    "vcodec": "none",
                    "acodec": "opus",
                    "language": "fr",
                    "language_preference": -1,
                    "url": stream_url("251"),
                },
                {
                    "format_id": "96",
                    "protocol": "m3u8_native",
                    "ext": "mp4",
                    "vcodec": "avc1",
                    "acodec": "mp4a.40.2",
                    "url": "https://manifest.googlevideo.com/x.m3u8",
                },
            ],
            "subtitles": {
                "en": [
                    {"ext": "json3", "url": "x"},
                    {"ext": "vtt", "url": CAPTION_URL, "name": "English"},
                ]
            },
            "automatic_captions": {
                "en-orig": [{"ext": "vtt", "url": CAPTION_URL, "name": "English (Original)"}],
                "de": [{"ext": "vtt", "url": CAPTION_URL, "name": "German"}],
            },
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
    """YouTube's servers, made up."""

    def __init__(self, statuses: list[int] | None = None, *, pages: bool = True) -> None:
        self.requests: list[tuple[str, dict[str, str], bytes | None]] = []
        self.statuses = statuses or []
        self.pages = pages

    @property
    def urls(self) -> list[str]:
        return [url for url, _headers, _body in self.requests]

    def __call__(
        self, url: str, headers: Mapping[str, str], body: bytes | None = None
    ) -> FakeUpstream:
        self.requests.append((url, dict(headers), body))
        parts = urlsplit(url)
        html = {"Content-Type": "text/html"}
        if parts.hostname == "www.youtube.com" and parts.path.startswith("/youtubei/v1/"):
            endpoint = parts.path.rsplit("/", 1)[1]
            answer: object = (
                yt.comments_response()
                if endpoint == "next"
                else {
                    "onResponseReceivedCommands": [
                        {
                            "appendContinuationItemsAction": {
                                "continuationItems": [yt.video_renderer(yt.THIRD, "Me at the zoo")]
                            }
                        }
                    ]
                }
            )
            return FakeUpstream(
                200, {"Content-Type": "application/json"}, json.dumps(answer).encode()
            )
        if parts.hostname == "www.youtube.com" and parts.path == "/api/timedtext":
            return FakeUpstream(200, {"Content-Type": "text/plain"}, b"WEBVTT\n")
        if parts.hostname == "www.youtube.com":
            if not self.pages:
                return FakeUpstream(200, html, b"<html>consent</html>")
            page = {
                "/watch": lambda: yt.html(yt.watch_page(), yt.player()),
                "/results": lambda: yt.html(yt.search_page()),
            }.get(parts.path, lambda: yt.html(yt.channel_page()))()
            return FakeUpstream(200, html, page.encode())
        if parts.hostname and parts.hostname.startswith("suggestqueries"):
            return FakeUpstream(200, {}, b'window.google.ac.h(["r",[["rick astley",0]]])')
        status = self.statuses.pop(0) if self.statuses else None
        if parts.hostname and parts.hostname.endswith(("ytimg.com", "ggpht.com")):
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
    return YouTubeConnector(FakeYoutubeDL, fetch or FakeFetch(), ffmpeg=False, sleep=no_wait)


def no_wait(_seconds: float) -> None:
    """Retries happen at once in tests."""


def get(
    connector: YouTubeConnector,
    context: AppContext,
    target: str,
    method: str = "GET",
    headers: Mapping[str, str] | None = None,
    body: object = None,
) -> Response:
    raw = b"" if body is None else json.dumps(body).encode()
    return connector.handle(Request.from_target(method, target, headers, raw), context)


def body_json(response: Response) -> object:
    assert isinstance(response.body, bytes)
    return json.loads(response.body)


def body_object(response: Response) -> Any:
    value = body_json(response)
    assert isinstance(value, dict)
    return value


def body_bytes(response: Response) -> bytes:
    return response.body if isinstance(response.body, bytes) else b"".join(response.body)


def proxied(url: str) -> str:
    return "api/images?url=" + quote(url, safe="")


# -- Browsing ------------------------------------------------------------------------


def test_health_reports_tool_versions(context: AppContext) -> None:
    health = body_object(get(app(), context, "/api/health"))

    assert health["status"] == "ok"
    assert health["yt_dlp"] == yt_dlp.version.__version__
    assert health["ffmpeg"] is False


def test_search_reads_the_results_page_as_a_signed_out_english_browser(
    context: AppContext,
) -> None:
    fetch = FakeFetch()

    page = body_object(get(app(fetch), context, "/api/search?q=rick+astley"))

    results = page["results"]
    assert isinstance(results, list)
    assert [video["id"] for video in results] == [yt.VIDEO, yt.OTHER]
    assert page["next"] == "search-2"
    url, headers, _body = fetch.requests[0]
    assert parse_qs(urlsplit(url).query) == {"search_query": ["rick astley"], "hl": ["en"]}
    assert headers["Cookie"] == "SOCS=CAI"
    # Images go through the app.
    assert results[0]["thumbnail"] == proxied(yt.THUMB.format(yt.VIDEO))


def test_more_results_come_from_the_api_with_the_page_client_version(
    context: AppContext,
) -> None:
    fetch = FakeFetch()
    connector = app(fetch)
    get(connector, context, "/api/search?q=rick")

    page = body_object(get(connector, context, "/api/search?continuation=search-2"))

    assert [video["id"] for video in page["results"]] == [yt.THIRD]
    url, headers, body = fetch.requests[-1]
    assert url.startswith("https://www.youtube.com/youtubei/v1/search")
    assert body is not None
    sent = json.loads(body)
    assert sent["continuation"] == "search-2"
    assert sent["context"]["client"]["clientVersion"] == "2.20991231.00.00"
    assert headers["X-YouTube-Client-Version"] == "2.20991231.00.00"


@pytest.mark.parametrize(
    "target",
    ["/api/search", "/api/search?q=", "/api/search?q=" + "x" * 201, "/api/search?continuation="],
)
def test_search_rejects_missing_or_huge_queries(context: AppContext, target: str) -> None:
    assert get(app(), context, target).status == 400


def test_suggestions(context: AppContext) -> None:
    answer = body_object(get(app(), context, "/api/suggestions?q=rick"))

    assert answer == {"suggestions": ["rick astley"]}


def test_watch_page_details_with_the_users_state(context: AppContext) -> None:
    connector = app()
    get(connector, context, f"/api/liked/{VIDEO_ID}", "PUT", body={"id": VIDEO_ID, "title": "T"})
    get(connector, context, f"/api/subscriptions/{yt.CHANNEL}", "PUT", body={"name": "Rick"})
    get(
        connector,
        context,
        f"/api/history/{VIDEO_ID}",
        "PUT",
        body={"card": {"id": VIDEO_ID, "title": "T"}, "position": 42},
    )

    details = body_object(get(connector, context, f"/api/videos/{VIDEO_ID}"))

    assert details["title"] == "Never Gonna Give You Up"
    assert details["liked"] is True
    assert details["disliked"] is False
    assert details["subscribed"] is True
    assert details["position"] == 42
    assert details["commentsToken"] == "comments-1"
    assert [video["id"] for video in details["related"]] == [yt.OTHER, yt.THIRD]


def test_watch_pages_are_cached(context: AppContext) -> None:
    fetch = FakeFetch()
    connector = app(fetch)

    get(connector, context, f"/api/videos/{VIDEO_ID}")
    get(connector, context, f"/api/videos/{VIDEO_ID}")

    assert len([url for url in fetch.urls if "/watch" in url]) == 1


def test_details_fall_back_to_yt_dlp_when_the_page_is_unreadable(context: AppContext) -> None:
    details = body_object(get(app(FakeFetch(pages=False)), context, f"/api/videos/{VIDEO_ID}"))

    assert details["title"] == "Never Gonna Give You Up"
    assert details["views"] == "1,234 views"
    assert details["related"] == []
    assert details["commentsToken"] is None


def test_comments_and_their_next_page(context: AppContext) -> None:
    fetch = FakeFetch()

    page = body_object(get(app(fetch), context, "/api/comments?continuation=comments-1"))

    assert page["count"] == "954"
    assert len(page["comments"]) == 2
    assert page["next"] == "comments-2"
    assert json.loads(fetch.requests[0][2] or b"")["continuation"] == "comments-1"
    assert get(app(), context, "/api/comments").status == 400


def test_more_suggestions(context: AppContext) -> None:
    page = body_object(get(app(), context, f"/api/videos/{VIDEO_ID}/related?continuation=x"))

    assert "related" in page


def test_channel_page_lists_its_videos_with_the_channel(context: AppContext) -> None:
    fetch = FakeFetch()

    page = body_object(get(app(fetch), context, f"/api/channels/{yt.CHANNEL}"))

    assert page["name"] == "Rick Astley"
    assert page["subscribed"] is False
    videos = page["videos"]
    assert isinstance(videos, list)
    assert videos[0]["channel"]["id"] == yt.CHANNEL
    assert fetch.urls[0].startswith(f"https://www.youtube.com/channel/{yt.CHANNEL}/videos?")


@pytest.mark.parametrize("channel", ["UCshort", "../../etc/passwd", "XX" + "a" * 22])
def test_channel_ids_are_checked(context: AppContext, channel: str) -> None:
    assert get(app(), context, f"/api/channels/{channel}").status in (400, 404)


@pytest.mark.parametrize("path", ["", "/stream", "/media", "/thumbnail", "/save"])
def test_rejects_malformed_video_ids(context: AppContext, path: str) -> None:
    method = "POST" if path == "/save" else "GET"
    assert get(app(), context, f"/api/videos/bad$id{path}", method).status in (400, 404)


# -- Images ----------------------------------------------------------------------------


def test_images_are_proxied_and_cached(context: AppContext) -> None:
    fetch = FakeFetch()
    connector = app(fetch)
    target = "/api/images?url=" + quote(yt.AVATAR)

    first = get(connector, context, target)
    second = get(connector, context, target)

    assert body_bytes(first) == body_bytes(second) == b"jpeg"
    assert first.headers["Content-Type"] == "image/jpeg"
    assert fetch.urls == [yt.AVATAR]


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.example/x.jpg",
        "http://i.ytimg.com/vi/x/hq.jpg",
        "https://i.ytimg.com.evil.example/x.jpg",
        "file:///etc/passwd",
        "https://169.254.169.254/latest",
    ],
)
def test_the_image_proxy_only_fetches_youtube_images(context: AppContext, url: str) -> None:
    fetch = FakeFetch()

    response = get(app(fetch), context, "/api/images?url=" + quote(url))

    assert response.status == 400
    assert fetch.requests == []


def test_thumbnails_by_video_id(context: AppContext) -> None:
    fetch = FakeFetch()

    get(app(fetch), context, f"/api/videos/{VIDEO_ID}/thumbnail")

    assert fetch.urls == [f"https://i.ytimg.com/vi/{VIDEO_ID}/mqdefault.jpg"]


# -- Playing ------------------------------------------------------------------------------


def test_media_lists_playable_streams_and_captions_without_urls(context: AppContext) -> None:
    response = get(app(), context, f"/api/videos/{VIDEO_ID}/media")

    text = body_bytes(response).decode()
    assert USER_IP not in text and "googlevideo" not in text and "secret" not in text
    media = body_object(response)
    formats = {f["itag"]: f for f in media["formats"]}
    assert sorted(formats) == ["137", "140", "18", "251"]
    assert formats["137"]["mime"] == 'video/mp4; codecs="avc1.640028"'
    assert formats["137"]["kind"] == "video"
    assert formats["18"]["kind"] == "muxed"
    assert formats["251"]["mime"] == 'audio/webm; codecs="opus"'
    assert formats["140"]["default"] is True
    assert formats["251"]["default"] is False
    assert media["captions"] == [
        {"id": "en", "label": "English", "language": "en", "auto": False},
        {"id": "en.auto", "label": "English (auto-generated)", "language": "en", "auto": True},
    ]


def test_streams_are_proxied_with_range_requests_without_leaking_upstream_details(
    context: AppContext,
) -> None:
    fetch = FakeFetch()

    response = get(
        app(fetch), context, f"/api/videos/{VIDEO_ID}/streams/137", headers={"Range": "bytes=0-3"}
    )

    assert response.status == 206
    assert body_bytes(response) == b"mp4!"
    assert response.headers["Content-Range"] == "bytes 0-3/100"
    assert "Set-Cookie" not in response.headers
    # First, a one-byte check that YouTube serves the resolved streams.
    probe_url, probe_headers, _body = fetch.requests[0]
    assert probe_url == stream_url("140")
    assert probe_headers["Range"] == "bytes=0-0"
    url, headers, _body = fetch.requests[1]
    assert url == stream_url("137")
    assert headers["Range"] == "bytes=0-3"


def test_the_plain_stream_is_the_muxed_360p_one(context: AppContext) -> None:
    fetch = FakeFetch()

    get(app(fetch), context, f"/api/videos/{VIDEO_ID}/stream")

    assert fetch.urls[-1] == stream_url("18")


def test_the_audio_tracks_of_dubbed_videos_are_kept(context: AppContext) -> None:
    class Dubbed(FakeYoutubeDL):
        def extract_info(self, url: str, download: bool = True) -> dict[str, object]:
            info = super().extract_info(url, download)
            formats = info["formats"]
            assert isinstance(formats, list)
            formats.append({**formats[3], "format_id": "140-1", "language": "fr"})
            return info

    media = body_object(
        get(YouTubeConnector(Dubbed, FakeFetch()), context, f"/api/videos/{VIDEO_ID}/media")
    )

    assert "140-1" in [f["itag"] for f in media["formats"]]


def test_unknown_streams_are_not_found(context: AppContext) -> None:
    assert get(app(), context, f"/api/videos/{VIDEO_ID}/streams/999").status == 404


def test_streams_are_resolved_once_and_reused(context: AppContext) -> None:
    connector = app()

    get(connector, context, f"/api/videos/{VIDEO_ID}/streams/137")
    get(connector, context, f"/api/videos/{VIDEO_ID}/streams/140")
    get(connector, context, f"/api/videos/{VIDEO_ID}/media")

    assert len(FakeYoutubeDL.calls) == 1


def test_refused_streams_are_resolved_again_before_reaching_the_player(
    context: AppContext,
) -> None:
    # The streams of the first two resolutions are refused, even when asked again.
    fetch = FakeFetch(statuses=[403] * 6)

    response = get(app(fetch), context, f"/api/videos/{VIDEO_ID}/media")

    assert response.status == 200
    assert len(FakeYoutubeDL.calls) == 3
    # The last resolution is not checked: there would be nothing left to try.
    assert len(fetch.requests) == 6


def test_streams_are_resolved_again_when_the_url_was_rejected(context: AppContext) -> None:
    fetch = FakeFetch(statuses=[206, 403, 403, 403])  # Accepted at first, then refused.

    response = get(app(fetch), context, f"/api/videos/{VIDEO_ID}/streams/137")

    assert response.status == 206
    assert len(FakeYoutubeDL.calls) == 2


def test_a_stream_refused_once_is_asked_again(context: AppContext) -> None:
    fetch = FakeFetch(statuses=[206, 403])

    response = get(app(fetch), context, f"/api/videos/{VIDEO_ID}/streams/137")

    assert response.status == 206
    assert len(FakeYoutubeDL.calls) == 1
    assert fetch.urls[1:] == [stream_url("137"), stream_url("137")]


def test_captions_are_served_as_webvtt(context: AppContext) -> None:
    fetch = FakeFetch()
    connector = app(fetch)

    response = get(connector, context, f"/api/videos/{VIDEO_ID}/captions/en.auto.vtt")

    assert response.status == 200
    assert response.headers["Content-Type"] == "text/vtt; charset=utf-8"
    assert body_bytes(response) == b"WEBVTT\n"
    assert get(connector, context, f"/api/videos/{VIDEO_ID}/captions/de.vtt").status == 404
    assert get(connector, context, f"/api/videos/{VIDEO_ID}/captions/..%2Fx.vtt").status == 400


# -- The user's library -----------------------------------------------------------------------


def test_history_records_and_forgets(context: AppContext) -> None:
    connector = app()
    card = {"id": VIDEO_ID, "title": "T", "views": "ignored"}

    assert (
        get(
            connector,
            context,
            f"/api/history/{VIDEO_ID}",
            "PUT",
            body={"card": card, "position": 12.5},
        ).status
        == 204
    )
    history = body_object(get(connector, context, "/api/history"))["videos"]
    assert isinstance(history, list)
    assert history[0]["id"] == VIDEO_ID
    assert history[0]["position"] == 12.5
    assert "views" not in history[0]
    # Searches now show where the video was left.
    results = body_object(get(connector, context, "/api/search?q=rick"))["results"]
    assert results[0]["position"] == 12.5

    get(connector, context, "/api/history", "DELETE")
    assert body_object(get(connector, context, "/api/history"))["videos"] == []


@pytest.mark.parametrize(
    "body",
    [
        None,
        [],
        {"card": {"id": "9bZkp7q19f0"}, "position": 1},
        {"card": {"id": VIDEO_ID}, "position": "soon"},
    ],
)
def test_history_rejects_bad_requests(context: AppContext, body: object) -> None:
    response = get(app(), context, f"/api/history/{VIDEO_ID}", "PUT", body=body)

    assert response.status == 400


def test_likes_and_dislikes(context: AppContext) -> None:
    connector = app()

    get(connector, context, f"/api/liked/{VIDEO_ID}", "PUT", body={"id": VIDEO_ID, "title": "T"})
    assert len(body_object(get(connector, context, "/api/liked"))["videos"]) == 1
    get(connector, context, f"/api/disliked/{VIDEO_ID}", "PUT")
    assert body_object(get(connector, context, "/api/liked"))["videos"] == []
    assert body_object(get(connector, context, f"/api/videos/{VIDEO_ID}"))["disliked"] is True


def test_subscriptions(context: AppContext) -> None:
    connector = app()

    response = get(
        connector,
        context,
        f"/api/subscriptions/{yt.CHANNEL}",
        "PUT",
        body={"name": "Rick", "avatar": proxied(yt.AVATAR)},
    )

    assert response.status == 204
    channels = body_object(get(connector, context, "/api/subscriptions"))["channels"]
    assert channels == [{"id": yt.CHANNEL, "name": "Rick", "avatar": proxied(yt.AVATAR)}]
    videos = body_object(get(connector, context, "/api/subscriptions/videos"))["videos"]
    assert [video["id"] for video in videos] == [yt.VIDEO, yt.OTHER]
    get(connector, context, f"/api/subscriptions/{yt.CHANNEL}", "DELETE")
    assert body_object(get(connector, context, "/api/subscriptions"))["channels"] == []
    assert get(connector, context, f"/api/subscriptions/{yt.CHANNEL}", "PUT", body={}).status == 400


def test_the_home_feed_starts_empty(context: AppContext) -> None:
    feed = body_object(get(app(), context, "/api/feed"))

    assert feed["empty"] is True


def test_library_data_lives_in_the_app_data_directory(context: AppContext) -> None:
    get(app(), context, "/api/history")

    assert (context.data_dir / "library.sqlite3").is_file()


# -- Saving ----------------------------------------------------------------------------------------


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
        "card": None,
    }
    jobs = body_json(get(connector, context, "/api/jobs"))
    assert jobs == {
        "jobs": [
            {
                "id": 1,
                "video": VIDEO_ID,
                "state": "done",
                "progress": 1.0,
                "error": None,
                "card": None,
            }
        ]
    }
    [outbox] = context.outbox()
    records = [json.loads(line) for line in (outbox / "entries.jsonl").read_text().splitlines()]
    puts = {record["key"] for record in records if record["op"] == "put"}
    assert puts == {CANONICAL, f"{CANONICAL}#info.json"}
    assert records[-1] == {"op": "commit"}
    assert not list((context.staging_dir / "work").iterdir())


def test_a_save_keeps_the_card_the_ui_sent(context: AppContext) -> None:
    connector = app()
    card = {"id": VIDEO_ID, "title": "T", "thumbnail": yt.THUMB.format(VIDEO_ID), "x": 1}

    job = body_object(
        get(connector, context, f"/api/videos/{VIDEO_ID}/save", "POST", body={"card": card})
    )
    connector.wait_for_saves(timeout=10)
    other = body_object(
        get(connector, context, f"/api/videos/{yt.OTHER}/save", "POST", body={"card": card})
    )

    assert job["card"] == {
        "id": VIDEO_ID,
        "title": "T",
        "thumbnail": proxied(yt.THUMB.format(VIDEO_ID)),
    }
    assert other["card"] is None  # Not this video's card.
    jobs = body_object(get(connector, context, "/api/jobs"))["jobs"]
    assert jobs[-1]["card"]["title"] == "T"


def test_a_failed_save_is_reported_and_leaves_nothing_behind(context: AppContext) -> None:
    class Broken(FakeYoutubeDL):
        def extract_info(self, url: str, download: bool = True) -> dict[str, object]:
            raise yt_dlp.utils.DownloadError("ERROR: [youtube] Video unavailable")

    connector = YouTubeConnector(Broken, FakeFetch(), ffmpeg=False, sleep=no_wait)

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

    response = get(YouTubeConnector(Broken, FakeFetch()), context, f"/api/videos/{VIDEO_ID}/media")

    assert response.status == 502
    assert body_json(response) == {
        "error": "This video is age-restricted: YouTube only plays it signed in."
    }


def test_youtube_errors_become_bad_gateway(context: AppContext) -> None:
    class Blocked(FakeFetch):
        def __call__(
            self, url: str, headers: Mapping[str, str], body: bytes | None = None
        ) -> FakeUpstream:
            return FakeUpstream(429, {}, b"")

    response = get(app(Blocked()), context, "/api/search?q=x")

    assert response.status == 502


def test_network_failures_become_service_unavailable(context: AppContext) -> None:
    class Offline(FakeFetch):
        def __call__(
            self, url: str, headers: Mapping[str, str], body: bytes | None = None
        ) -> FakeUpstream:
            raise OSError("network is unreachable")

    response = get(app(Offline()), context, "/api/search?q=x")

    assert response.status == 503


def test_unknown_routes_and_methods(context: AppContext) -> None:
    assert get(app(), context, "/api/nope").status == 404
    assert get(app(), context, "/api/search?q=x", "DELETE").status == 405


@pytest.mark.parametrize(
    ("raw", "shown"),
    [
        (
            "ERROR: [youtube] abc: Sign in to confirm your age. This video may be"
            " inappropriate. Use --cookies-from-browser or --cookies for the authentication.",
            "This video is age-restricted: YouTube only plays it signed in.",
        ),
        (
            "ERROR: [youtube] abc: Sign in to confirm you\u2019re not a bot. Use --cookies",
            "YouTube asks to confirm this is not a bot. Try again in a few minutes.",
        ),
        ("ERROR: [youtube] abc: Some new failure. Use --cookies-from-browser", "Some new failure."),
    ],
)
def test_yt_dlp_errors_are_readable(raw: str, shown: str) -> None:
    assert friendly_error(raw) == shown
