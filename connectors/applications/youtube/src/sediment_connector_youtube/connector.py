"""The YouTube application: YouTube's interface, private, with offline saves.

API served to the app's UI (Sediment forwards `/apps/youtube/api/...` here).
Image URLs in answers point to `api/images`; stream URLs never leave the app.

| Route | Purpose |
| --- | --- |
| `GET /api/health` | status and tool versions |
| `GET /api/feed?chip=` | home feed, built locally (see `feed.py`) |
| `GET /api/search?q=&continuation=` | search videos |
| `GET /api/suggestions?q=` | search suggestions |
| `GET /api/videos/{id}` | watch page: details, suggestions, comments token, user state |
| `GET /api/videos/{id}/related?continuation=` | more suggestions |
| `GET /api/videos/{id}/media` | playable streams and caption tracks |
| `GET /api/videos/{id}/stream` | the 360p audio+video stream (range requests) |
| `GET /api/videos/{id}/streams/{itag}` | one audio or video stream (range requests) |
| `GET /api/videos/{id}/captions/{track}` | one caption track (WebVTT) |
| `GET /api/videos/{id}/thumbnail` | thumbnail |
| `POST /api/videos/{id}/save` | download a video (background job), with its `{card}` |
| `GET /api/jobs` | save jobs and their progress |
| `GET /api/comments?continuation=` | a page of comments or replies |
| `GET /api/channels/{id}?continuation=` | channel page and its videos |
| `GET /api/images?url=` | a YouTube image (proxied) |
| `GET /api/history`, `DELETE /api/history` | watch history; clear it |
| `PUT /api/history/{id}` | record a watch: `{card, position}` |
| `DELETE /api/history/{id}` | forget one watched video |
| `GET /api/liked`, `PUT /api/liked/{id}`, `DELETE /api/liked/{id}` | liked videos |
| `PUT /api/disliked/{id}`, `DELETE /api/disliked/{id}` | dislike (hidden from the feed) |
| `GET /api/subscriptions` | subscribed channels |
| `GET /api/subscriptions/videos` | latest uploads of subscribed channels |
| `PUT /api/subscriptions/{channel}`, `DELETE ...` | subscribe `{name, avatar}`; unsubscribe |

History, likes and subscriptions are the user's: they stay in the app's data
directory (`library.py`) and are never sent anywhere.

Saved videos are read back by the UI from Sediment (`/api/sources/youtube/...`),
which works offline. One saved video produces three entries:

| Key | Content | Storage class |
| --- | --- | --- |
| `https://www.youtube.com/watch?v=<id>` | the video file | raw-seekable |
| `https://www.youtube.com/watch?v=<id>#info.json` | public metadata (JSON) | text |
| `https://www.youtube.com/watch?v=<id>#thumbnail` | the thumbnail, if any | media |
"""

import json
import logging
import re
import shutil
import tempfile
import threading
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Final
from urllib.parse import urlencode

import yt_dlp

from sediment_connector import (
    AppContext,
    ApplicationConnector,
    Archive,
    JSONValue,
    Request,
    Response,
    Router,
    StorageClass,
)
from sediment_connector_youtube import pages
from sediment_connector_youtube.cache import TtlCache
from sediment_connector_youtube.extractor import (
    Media,
    YoutubeDLFactory,
    details,
    download_params,
    real_youtube_dl,
    resolve_media,
    yt_dlp_version,
)
from sediment_connector_youtube.feed import Feed
from sediment_connector_youtube.ids import (
    INFO_SUFFIX,
    THUMBNAIL_SUFFIX,
    is_video_id,
    video_id,
    watch_url,
)
from sediment_connector_youtube.jobs import SaveQueue
from sediment_connector_youtube.library import Library, clean_card
from sediment_connector_youtube.metadata import public_metadata, published_at
from sediment_connector_youtube.upstream import (
    Fetcher,
    ImageCache,
    PooledFetcher,
    fetch_media,
    proxy,
)
from sediment_connector_youtube.web import YouTubeError, YouTubeWeb

type JSON = dict[str, JSONValue]

log = logging.getLogger(__name__)

MAX_QUERY_LENGTH: Final = 200
MAX_TOKEN_LENGTH: Final = 4096
"""Continuation tokens are opaque strings from YouTube, a few hundred characters long."""
SUGGESTIONS_URL: Final = "https://suggestqueries-clients6.youtube.com/complete/search"
WATCH_CACHE_SECONDS: Final = 600.0
"""How long the parsed watch page of a video is reused."""
MUXED_ITAG: Final = "18"
RESOLVE_ATTEMPTS: Final = 3
"""Resolutions tried while YouTube refuses the stream URLs it gave."""
"""The 360p stream with audio and video together, played without MediaSource."""

_CHANNEL_ID_RE: Final = re.compile(r"^UC[A-Za-z0-9_-]{22}$")
_CAPTION_ID_RE: Final = re.compile(r"^[A-Za-z0-9_-]{1,20}(\.auto)?$")

_MIME_TYPES: Final = {
    ".mp4": "video/mp4",
    ".webm": "video/webm",
    ".mkv": "video/x-matroska",
    ".3gp": "video/3gpp",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".png": "image/png",
}


_KNOWN_ERRORS: Final = (
    ("confirm your age", "This video is age-restricted: YouTube only plays it signed in."),
    ("not a bot", "YouTube asks to confirm this is not a bot. Try again in a few minutes."),
    ("Private video", "This video is private."),
    ("Video unavailable", "This video is unavailable."),
)


def friendly_error(message: str) -> str:
    """yt-dlp's error, as the user should read it: without its advice about cookies."""
    for marker, text in _KNOWN_ERRORS:
        if marker in message:
            return text
    message = re.sub(r"^(ERROR: )?\[[^\]]+\] [^:]+: ", "", message)
    return message.split(" Use --cookies", 1)[0].strip()


def image_url(url: str) -> str:
    """The app's URL for a YouTube image (relative to the UI)."""
    return "api/images?" + urlencode({"url": url})


def is_channel_id(value: str) -> bool:
    """Whether `value` has the shape of a channel id (`UC` and 22 characters)."""
    return _CHANNEL_ID_RE.match(value) is not None


class YouTubeConnector(ApplicationConnector):
    """YouTube's interface, private, with offline saves."""

    def __init__(
        self,
        youtube_dl: YoutubeDLFactory = real_youtube_dl,
        fetch: Fetcher | None = None,
        *,
        ffmpeg: bool | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._youtube_dl = youtube_dl
        fetch = fetch or PooledFetcher()
        self._fetch = fetch
        self._sleep = sleep
        self._ffmpeg = shutil.which("ffmpeg") is not None if ffmpeg is None else ffmpeg
        self._web = YouTubeWeb(fetch)
        self._images = ImageCache(fetch)
        self._watch_pages: TtlCache[str, JSON] = TtlCache(WATCH_CACHE_SECONDS, 128)
        self._media: TtlCache[str, Media] = TtlCache(3600.0, 64)
        self._feed = Feed(self._web, self._related)
        self._lock = threading.Lock()
        self._queue: SaveQueue | None = None
        self._library: Library | None = None
        self._cache_dir: Path | None = None
        self._router = Router()
        routes: list[tuple[str, str, Callable[[Request, dict[str, str]], Response]]] = [
            ("GET", "/api/health", self._health),
            ("GET", "/api/feed", self._home),
            ("GET", "/api/search", self._search),
            ("GET", "/api/suggestions", self._suggestions),
            ("GET", "/api/videos/{id}", self._watch),
            ("GET", "/api/videos/{id}/related", self._more_related),
            ("GET", "/api/videos/{id}/media", self._media_list),
            ("GET", "/api/videos/{id}/stream", self._muxed_stream),
            ("GET", "/api/videos/{id}/streams/{itag}", self._stream),
            ("GET", "/api/videos/{id}/captions/{track}", self._caption),
            ("GET", "/api/videos/{id}/thumbnail", self._thumbnail),
            ("POST", "/api/videos/{id}/save", self._save),
            ("GET", "/api/jobs", self._jobs),
            ("GET", "/api/comments", self._comments),
            ("GET", "/api/channels/{id}", self._channel),
            ("GET", "/api/images", self._image),
            ("GET", "/api/history", self._history),
            ("DELETE", "/api/history", self._clear_history),
            ("PUT", "/api/history/{id}", self._record_watch),
            ("DELETE", "/api/history/{id}", self._forget),
            ("GET", "/api/liked", self._liked),
            ("PUT", "/api/liked/{id}", self._like),
            ("DELETE", "/api/liked/{id}", self._unlike),
            ("PUT", "/api/disliked/{id}", self._dislike),
            ("DELETE", "/api/disliked/{id}", self._undislike),
            ("GET", "/api/subscriptions", self._subscriptions),
            ("GET", "/api/subscriptions/videos", self._subscription_videos),
            ("PUT", "/api/subscriptions/{id}", self._subscribe),
            ("DELETE", "/api/subscriptions/{id}", self._unsubscribe),
        ]
        for method, pattern, handler in routes:
            self._router.add(method, pattern, handler)

    # -- ApplicationConnector ------------------------------------------------

    def accepts(self, url: str) -> bool:
        """Whether `url` is a YouTube video URL (watch, youtu.be, shorts, embed, live)."""
        return video_id(url) is not None

    def save_item(self, url: str, archive: Archive) -> None:
        """Download the video at `url` and put the video, metadata and thumbnail, then commit."""
        found = video_id(url)
        if found is None:
            raise ValueError(f"not a YouTube video URL: {url!r}")
        self._save_video(found, archive, lambda _fraction: None)

    def handle(self, request: Request, context: AppContext) -> Response:
        """Answer the UI. See the module documentation for the routes."""
        with self._lock:
            if self._queue is None:
                self._queue = SaveQueue(
                    lambda video, progress: self._save_job(context, video, progress)
                )
            if self._library is None:
                self._library = Library(context.data_dir)
                self._cache_dir = context.data_dir / "cache" / "yt-dlp"
        try:
            return self._router.dispatch(request)
        except yt_dlp.utils.DownloadError as error:
            return Response.error(502, friendly_error(str(error)))
        except YouTubeError as error:
            return Response.error(502, str(error))
        except OSError:
            return Response.error(503, "cannot reach YouTube")
        except LookupError as error:
            return Response.error(404, str(error))
        except ValueError as error:
            return Response.error(400, str(error))

    @property
    def library(self) -> Library:
        """The user database (opened by the first request)."""
        assert self._library is not None  # created by handle()
        return self._library

    # -- Browsing ----------------------------------------------------------------

    def _health(self, _request: Request, _params: dict[str, str]) -> Response:
        return Response.json(
            {
                "status": "ok",
                "yt_dlp": yt_dlp_version(),
                "ffmpeg": self._ffmpeg,
                "deno": shutil.which("deno") is not None,
            }
        )

    def _home(self, request: Request, _params: dict[str, str]) -> Response:
        feed = self._feed.home(self.library, request.param("chip") or "all")
        feed["items"] = self._with_progress(feed["items"])
        return self._json(feed)

    def _search(self, request: Request, _params: dict[str, str]) -> Response:
        continuation = _token(request)
        if continuation:
            found, next_token = pages.cards(
                pages.continuation_items(self._web.api("search", {"continuation": continuation}))
            )
        else:
            query = _query(request)
            page = self._web.page("/results", {"search_query": query})
            found, next_token = pages.cards(page.initial_data.get("contents"))
        return self._json({"results": self._with_progress(found), "next": next_token})

    def _suggestions(self, request: Request, _params: dict[str, str]) -> Response:
        query = _query(request)
        body = self._web.get_text(
            SUGGESTIONS_URL
            + "?"
            + urlencode({"client": "youtube", "ds": "yt", "hl": "en", "q": query})
        )
        return Response.json({"suggestions": pages.suggestions(body)})

    def _watch(self, _request: Request, params: dict[str, str]) -> Response:
        video = _video(params)
        try:
            found = dict(self._watch_page(video))
        except YouTubeError:
            # The page could not be read: yt-dlp still knows the essentials.
            log.warning("watch page of %s unreadable, using yt-dlp", video, exc_info=True)
            found = _details_from_yt_dlp(details(self._youtube_dl, video))
        channel = found.get("channel")
        channel_id = channel.get("id") if isinstance(channel, dict) else None
        found["related"] = self._with_progress(found.get("related"))
        found["liked"] = self.library.is_liked(video)
        found["disliked"] = video in self.library.disliked()
        found["subscribed"] = isinstance(channel_id, str) and self.library.is_subscribed(channel_id)
        found["position"] = self.library.positions([video]).get(video, 0.0)
        return self._json(found)

    def _more_related(self, request: Request, params: dict[str, str]) -> Response:
        _video(params)
        continuation = _required_token(request)
        found, next_token = pages.cards(
            pages.continuation_items(self._web.api("next", {"continuation": continuation}))
        )
        return self._json({"related": self._with_progress(found), "next": next_token})

    def _comments(self, request: Request, _params: dict[str, str]) -> Response:
        continuation = _required_token(request)
        return self._json(pages.comments(self._web.api("next", {"continuation": continuation})))

    def _channel(self, request: Request, params: dict[str, str]) -> Response:
        channel = params["id"]
        if not is_channel_id(channel):
            return Response.error(400, "invalid channel id")
        continuation = _token(request)
        if continuation:
            found, next_token = pages.cards(
                pages.continuation_items(self._web.api("browse", {"continuation": continuation}))
            )
            return self._json({"videos": self._with_progress(found), "next": next_token})
        page = pages.channel(self._web.page(f"/channel/{channel}/videos").initial_data)
        owner = {"id": channel, "name": page.get("name"), "avatar": page.get("avatar")}
        videos = page.get("videos")
        page["videos"] = self._with_progress(
            [{**video, "channel": owner} for video in videos if isinstance(video, dict)]
            if isinstance(videos, list)
            else []
        )
        page["subscribed"] = self.library.is_subscribed(channel)
        return self._json(page)

    def _image(self, request: Request, _params: dict[str, str]) -> Response:
        return self._images.get(request.param("url") or "")

    def _thumbnail(self, _request: Request, params: dict[str, str]) -> Response:
        return self._images.get(pages.default_thumbnail(_video(params)))

    # -- Playing -------------------------------------------------------------------

    def _media_list(self, _request: Request, params: dict[str, str]) -> Response:
        return Response.json(self._resolved(_video(params)).to_json())

    def _muxed_stream(self, request: Request, params: dict[str, str]) -> Response:
        return self._stream(request, {"id": params["id"], "itag": MUXED_ITAG})

    def _stream(self, request: Request, params: dict[str, str]) -> Response:
        video, itag = _video(params), params["itag"]
        media = self._resolved(video)
        if itag not in media.formats:
            if itag == MUXED_ITAG:
                muxed = [f for f in media.formats.values() if f.kind == "muxed"]
                if not muxed:
                    raise LookupError(f"no audio and video stream for {video}")
                itag = muxed[0].itag
            else:
                raise LookupError(f"no stream {itag} for {video}")
        stream = media.formats[itag].stream
        response = proxy(
            self._fetch, stream.url, stream.headers, request.headers.get("range"), self._sleep
        )
        if response.status == 502:
            # The URL may have expired early: resolve again once.
            self._media.pop(video)
            stream = self._resolved(video).formats[itag].stream
            response = proxy(
                self._fetch, stream.url, stream.headers, request.headers.get("range"), self._sleep
            )
        return response

    def _caption(self, _request: Request, params: dict[str, str]) -> Response:
        video, track = _video(params), params["track"].removesuffix(".vtt")
        if not _CAPTION_ID_RE.match(track):
            return Response.error(400, "invalid caption track")
        caption = self._resolved(video).captions.get(track)
        if caption is None:
            raise LookupError(f"no caption track {track} for {video}")
        response = proxy(self._fetch, caption.stream.url, caption.stream.headers, None)
        if response.status == 200:
            response.headers["Content-Type"] = "text/vtt; charset=utf-8"
            response.headers.pop("Content-Length", None)
        return response

    def _resolved(self, video: str) -> Media:
        def compute(key: str) -> Media:
            # YouTube sometimes hands out stream URLs it then refuses (403)
            # for a while: check one before giving them to the player, and
            # resolve again if it is refused.
            for attempt in range(1, RESOLVE_ATTEMPTS + 1):
                media = resolve_media(self._youtube_dl, key, cache_dir=self._cache_dir)
                if attempt == RESOLVE_ATTEMPTS or self._accepted(media):
                    return media
                log.info("streams of %s refused, resolving again", key)
            raise AssertionError("unreachable")

        media = self._media.get(video, compute)
        if media.expires_at <= time.time():
            self._media.pop(video)
            media = self._media.get(video, compute)
        return media

    def _accepted(self, media: Media) -> bool:
        """Whether YouTube serves the first byte of one of `media`'s streams."""
        format_ = next(
            (f for f in media.formats.values() if f.kind == "audio"),
            next(iter(media.formats.values())),
        )
        try:
            response = fetch_media(
                self._fetch,
                format_.stream.url,
                {**format_.stream.headers, "Range": "bytes=0-0"},
                self._sleep,
            )
        except OSError:
            return True  # The network is down: nothing a new resolution would fix.
        try:
            response.read()
        finally:
            response.close()
        return response.status in (200, 206)

    # -- Saving ----------------------------------------------------------------------

    def _save(self, request: Request, params: dict[str, str]) -> Response:
        video = _video(params)
        # The UI may send the video's card, to show the download nicely.
        body = request.json() if request.body else None
        card = body.get("card") if isinstance(body, dict) else None
        cleaned = clean_card(card) if isinstance(card, dict) and card.get("id") == video else None
        assert self._queue is not None  # created by handle()
        response = self._json(self._queue.submit(video, cleaned).to_json())
        response.status = 202
        return response

    def _jobs(self, _request: Request, _params: dict[str, str]) -> Response:
        assert self._queue is not None  # created by handle()
        return self._json({"jobs": list(self._queue.snapshot())})

    # -- The user's library ------------------------------------------------------------

    def _history(self, _request: Request, _params: dict[str, str]) -> Response:
        return self._json({"videos": list(self.library.history())})

    def _clear_history(self, _request: Request, _params: dict[str, str]) -> Response:
        self.library.forget()
        return Response(204)

    def _record_watch(self, request: Request, params: dict[str, str]) -> Response:
        video = _video(params)
        body = _object(request)
        card, position = body.get("card"), body.get("position", 0)
        if not isinstance(card, dict) or card.get("id") != video:
            raise ValueError("expected {card, position} for this video")
        if not isinstance(position, int | float) or isinstance(position, bool):
            raise ValueError("position must be a number of seconds")
        self.library.record_watch(card, float(position))
        return Response(204)

    def _forget(self, _request: Request, params: dict[str, str]) -> Response:
        self.library.forget(_video(params))
        return Response(204)

    def _liked(self, _request: Request, _params: dict[str, str]) -> Response:
        return self._json({"videos": list(self.library.liked())})

    def _like(self, request: Request, params: dict[str, str]) -> Response:
        video = _video(params)
        card = _object(request)
        if card.get("id") != video:
            raise ValueError("expected the card of this video")
        self.library.like(card)
        return Response(204)

    def _unlike(self, _request: Request, params: dict[str, str]) -> Response:
        self.library.unlike(_video(params))
        return Response(204)

    def _dislike(self, _request: Request, params: dict[str, str]) -> Response:
        self.library.dislike(_video(params))
        return Response(204)

    def _undislike(self, _request: Request, params: dict[str, str]) -> Response:
        self.library.undislike(_video(params))
        return Response(204)

    def _subscriptions(self, _request: Request, _params: dict[str, str]) -> Response:
        return self._json({"channels": list(self.library.subscriptions())})

    def _subscription_videos(self, _request: Request, _params: dict[str, str]) -> Response:
        feed = self._feed.home(self.library, "subscriptions")
        chosen = (
            feed["items"]
            if any(
                isinstance(chip, dict) and chip.get("id") == "subscriptions"
                for chip in (feed["chips"] if isinstance(feed["chips"], list) else [])
            )
            else []
        )
        return self._json({"videos": self._with_progress(chosen)})

    def _subscribe(self, request: Request, params: dict[str, str]) -> Response:
        channel = params["id"]
        if not is_channel_id(channel):
            return Response.error(400, "invalid channel id")
        body = _object(request)
        name, avatar = body.get("name"), body.get("avatar")
        if not isinstance(name, str) or not name:
            raise ValueError("expected {name, avatar}")
        self.library.subscribe(channel, name, avatar if isinstance(avatar, str) else None)
        return Response(204)

    def _unsubscribe(self, _request: Request, params: dict[str, str]) -> Response:
        channel = params["id"]
        if not is_channel_id(channel):
            return Response.error(400, "invalid channel id")
        self.library.unsubscribe(channel)
        return Response(204)

    # -- Helpers ---------------------------------------------------------------

    def wait_for_saves(self, timeout: float | None = None) -> None:
        """Block until queued saves have finished (for tests)."""
        if self._queue is not None:
            self._queue.wait_idle(timeout)

    def _watch_page(self, video: str) -> JSON:
        def compute(key: str) -> JSON:
            page = self._web.page("/watch", {"v": key})
            found = pages.watch(page.initial_data, page.player)
            if found.get("id") != key:
                raise YouTubeError("the watch page is not about this video")
            return found

        return self._watch_pages.get(video, compute)

    def _related(self, video: str) -> list[JSON]:
        related = self._watch_page(video).get("related")
        return (
            [card for card in related if isinstance(card, dict)]
            if isinstance(related, list)
            else []
        )

    def _with_progress(self, videos: JSONValue) -> list[JSONValue]:
        """`videos` with `position`, for those the user started watching."""
        found = (
            [video for video in videos if isinstance(video, dict)]
            if isinstance(videos, list)
            else []
        )
        positions = self.library.positions(
            [str(video["id"]) for video in found if isinstance(video.get("id"), str)]
        )
        return [
            {**video, "position": positions[str(video["id"])]}
            if video.get("id") in positions
            else video
            for video in found
        ]

    def _json(self, value: JSONValue) -> Response:
        """A JSON answer, with YouTube's image URLs pointing at the image proxy."""
        return Response.json(pages.rewrite_images(value, image_url))

    def _save_job(self, context: AppContext, video: str, progress: Callable[[float], None]) -> None:
        with context.save_job() as archive:
            self._save_video(video, archive, progress)

    def _save_video(self, video: str, archive: Archive, progress: Callable[[float], None]) -> None:
        canonical = watch_url(video)
        with tempfile.TemporaryDirectory(prefix="sediment-youtube-") as tmp:
            params = download_params(Path(tmp), ffmpeg=self._ffmpeg, cache_dir=self._cache_dir)
            params["progress_hooks"] = [_progress_hook(progress)]
            with self._youtube_dl(params) as downloader:
                info = downloader.extract_info(canonical, download=True)
            if not info:
                raise RuntimeError(f"yt-dlp returned no information for {canonical}")
            _archive_download(archive, info, canonical)
        archive.commit()


def _video(params: Mapping[str, str]) -> str:
    video = params["id"]
    if not is_video_id(video):
        raise ValueError("invalid video id")
    return video


def _query(request: Request) -> str:
    query = (request.param("q") or "").strip()
    if not query:
        raise ValueError("missing search query `q`")
    if len(query) > MAX_QUERY_LENGTH:
        raise ValueError(f"search query longer than {MAX_QUERY_LENGTH} characters")
    return query


def _token(request: Request) -> str | None:
    value = request.param("continuation")
    if value is not None and (not value or len(value) > MAX_TOKEN_LENGTH):
        raise ValueError("invalid continuation token")
    return value


def _required_token(request: Request) -> str:
    value = _token(request)
    if value is None:
        raise ValueError("missing continuation token")
    return value


def _object(request: Request) -> dict[str, JSONValue]:
    body = request.json()
    if not isinstance(body, dict):
        raise ValueError("expected a JSON object")
    return body


def _details_from_yt_dlp(info: JSON) -> JSON:
    """The watch page shape, from yt-dlp's public metadata (no suggestions, no comments)."""
    description = info.get("description")
    channel_id = info.get("channel_id")
    return {
        "id": info.get("id"),
        "title": info.get("title"),
        "channel": {"id": channel_id, "name": info.get("channel") or info.get("uploader")},
        "duration": info.get("duration"),
        "views": f"{info['view_count']:,} views"
        if isinstance(info.get("view_count"), int)
        else None,
        "likes": f"{info['like_count']:,}" if isinstance(info.get("like_count"), int) else None,
        "description": {"text": description if isinstance(description, str) else "", "links": []},
        "playable": True,
        "commentsToken": None,
        "related": [],
        "relatedNext": None,
    }


def _archive_download(archive: Archive, info: Mapping[str, object], canonical: str) -> None:
    video = _downloaded_file(info)
    thumbnail = _thumbnail_file(info)
    timestamp = published_at(info)
    info_key = canonical + INFO_SUFFIX
    thumbnail_key = canonical + THUMBNAIL_SUFFIX if thumbnail else None

    metadata = public_metadata(info, canonical)
    archive.put(
        info_key,
        json.dumps(metadata, ensure_ascii=False, indent=2).encode("utf-8"),
        mime="application/json",
        storage_class=StorageClass.TEXT,
        timestamp=timestamp,
    )
    if thumbnail is not None and thumbnail_key is not None:
        with thumbnail.open("rb") as stream:
            archive.put(
                thumbnail_key,
                stream,
                mime=_mime_type(thumbnail),
                storage_class=StorageClass.MEDIA,
                timestamp=timestamp,
            )
    with video.open("rb") as stream:
        archive.put(
            canonical,
            stream,
            mime=_mime_type(video),
            storage_class=StorageClass.RAW_SEEKABLE,
            timestamp=timestamp,
            metadata={
                "title": metadata.get("title"),
                "channel": metadata.get("channel"),
                "duration": metadata.get("duration"),
                "info": info_key,
                "thumbnail": thumbnail_key,
            },
        )


def _progress_hook(progress: Callable[[float], None]) -> Callable[[dict[str, object]], None]:
    def hook(status: dict[str, object]) -> None:
        if status.get("status") != "downloading":
            return
        done = status.get("downloaded_bytes")
        total = status.get("total_bytes") or status.get("total_bytes_estimate")
        if isinstance(done, int | float) and isinstance(total, int | float) and total > 0:
            # Video and audio download one after the other: keep below 1 until saved.
            progress(min(0.99, done / total))

    return hook


def _downloaded_file(info: Mapping[str, object]) -> Path:
    downloads = info.get("requested_downloads")
    if isinstance(downloads, list) and downloads and isinstance(downloads[0], Mapping):
        path = downloads[0].get("filepath")
        if isinstance(path, str) and Path(path).is_file():
            return Path(path)
    raise RuntimeError("yt-dlp did not report a downloaded video file")


def _thumbnail_file(info: Mapping[str, object]) -> Path | None:
    # With `writethumbnail`, yt-dlp writes the best thumbnail and records its path.
    thumbnails = info.get("thumbnails")
    if not isinstance(thumbnails, list):
        return None
    for thumbnail in reversed(thumbnails):
        if isinstance(thumbnail, Mapping):
            path = thumbnail.get("filepath")
            if isinstance(path, str) and Path(path).is_file():
                return Path(path)
    return None


def _mime_type(path: Path) -> str:
    return _MIME_TYPES.get(path.suffix.lower(), "application/octet-stream")
