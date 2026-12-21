"""The YouTube application: search, watch, and save videos for offline viewing.

API served to the app's UI (Sediment forwards `/apps/youtube/api/...` here):

| Route | Purpose |
| --- | --- |
| `GET /api/health` | status and tool versions |
| `GET /api/search?q=` | search videos |
| `GET /api/videos/{id}` | public details of a video |
| `GET /api/videos/{id}/stream` | play a video live (proxied, range requests) |
| `GET /api/videos/{id}/thumbnail` | thumbnail (proxied) |
| `POST /api/videos/{id}/save` | save a video for offline viewing (background job) |
| `GET /api/jobs` | save jobs and their progress |

Saved videos are read back by the UI from Sediment (`/api/sources/youtube/...`),
which works offline. One saved video produces three entries:

| Key | Content | Storage class |
| --- | --- | --- |
| `https://www.youtube.com/watch?v=<id>` | the video file | raw-seekable |
| `https://www.youtube.com/watch?v=<id>#info.json` | public metadata (JSON) | text |
| `https://www.youtube.com/watch?v=<id>#thumbnail` | the thumbnail, if any | media |
"""

import json
import shutil
import tempfile
import threading
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Final

import yt_dlp

from sediment_connector import (
    AppContext,
    ApplicationConnector,
    Archive,
    Request,
    Response,
    Router,
    StorageClass,
)
from sediment_connector_youtube.extractor import (
    Stream,
    YoutubeDLFactory,
    details,
    download_params,
    real_youtube_dl,
    resolve_stream,
    search,
    yt_dlp_version,
)
from sediment_connector_youtube.ids import (
    INFO_SUFFIX,
    THUMBNAIL_SUFFIX,
    is_video_id,
    video_id,
    watch_url,
)
from sediment_connector_youtube.jobs import SaveQueue
from sediment_connector_youtube.metadata import public_metadata, published_at
from sediment_connector_youtube.upstream import Fetcher, ThumbnailCache, proxy, urllib_fetch

MAX_QUERY_LENGTH: Final = 200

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


class YouTubeConnector(ApplicationConnector):
    """Search, watch and save YouTube videos."""

    def __init__(
        self,
        youtube_dl: YoutubeDLFactory = real_youtube_dl,
        fetch: Fetcher = urllib_fetch,
        *,
        ffmpeg: bool | None = None,
    ) -> None:
        self._youtube_dl = youtube_dl
        self._fetch = fetch
        self._ffmpeg = shutil.which("ffmpeg") is not None if ffmpeg is None else ffmpeg
        self._thumbnails = ThumbnailCache(fetch)
        self._streams: dict[str, Stream] = {}
        self._lock = threading.Lock()
        self._queue: SaveQueue | None = None
        self._router = Router()
        self._router.add("GET", "/api/health", self._health)
        self._router.add("GET", "/api/search", self._search)
        self._router.add("GET", "/api/videos/{id}", self._details)
        self._router.add("GET", "/api/videos/{id}/stream", self._stream)
        self._router.add("GET", "/api/videos/{id}/thumbnail", self._thumbnail)
        self._router.add("POST", "/api/videos/{id}/save", self._save)
        self._router.add("GET", "/api/jobs", self._jobs)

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
        try:
            return self._router.dispatch(request)
        except yt_dlp.utils.DownloadError as error:
            return Response.error(502, str(error).removeprefix("ERROR: "))
        except OSError:
            return Response.error(503, "cannot reach YouTube")
        except LookupError as error:
            return Response.error(404, str(error))

    # -- Routes ----------------------------------------------------------------

    def _health(self, _request: Request, _params: dict[str, str]) -> Response:
        return Response.json(
            {
                "status": "ok",
                "yt_dlp": yt_dlp_version(),
                "ffmpeg": self._ffmpeg,
                "deno": shutil.which("deno") is not None,
            }
        )

    def _search(self, request: Request, _params: dict[str, str]) -> Response:
        query = (request.param("q") or "").strip()
        if not query:
            return Response.error(400, "missing search query `q`")
        if len(query) > MAX_QUERY_LENGTH:
            return Response.error(400, f"search query longer than {MAX_QUERY_LENGTH} characters")
        results = search(self._youtube_dl, query)
        return Response.json({"results": [result.to_json() for result in results]})

    def _details(self, _request: Request, params: dict[str, str]) -> Response:
        video = params["id"]
        if not is_video_id(video):
            return Response.error(400, "invalid video id")
        return Response.json(details(self._youtube_dl, video))

    def _stream(self, request: Request, params: dict[str, str]) -> Response:
        video = params["id"]
        if not is_video_id(video):
            return Response.error(400, "invalid video id")
        stream = self._resolved_stream(video)
        response = proxy(self._fetch, stream.url, stream.headers, request.headers.get("range"))
        if response.status == 502:
            # The URL may have expired early: resolve again once.
            with self._lock:
                self._streams.pop(video, None)
            stream = self._resolved_stream(video)
            response = proxy(self._fetch, stream.url, stream.headers, request.headers.get("range"))
        return response

    def _thumbnail(self, _request: Request, params: dict[str, str]) -> Response:
        video = params["id"]
        if not is_video_id(video):
            return Response.error(400, "invalid video id")
        return self._thumbnails.get(video)

    def _save(self, _request: Request, params: dict[str, str]) -> Response:
        video = params["id"]
        if not is_video_id(video):
            return Response.error(400, "invalid video id")
        assert self._queue is not None  # created by handle()
        return Response.json(self._queue.submit(video).to_json(), status=202)

    def _jobs(self, _request: Request, _params: dict[str, str]) -> Response:
        assert self._queue is not None  # created by handle()
        return Response.json({"jobs": self._queue.snapshot()})

    # -- Helpers ---------------------------------------------------------------

    def wait_for_saves(self, timeout: float | None = None) -> None:
        """Block until queued saves have finished (for tests)."""
        if self._queue is not None:
            self._queue.wait_idle(timeout)

    def _resolved_stream(self, video: str) -> Stream:
        with self._lock:
            cached = self._streams.get(video)
        if cached is not None and cached.expires_at > time.time():
            return cached
        stream = resolve_stream(self._youtube_dl, video)
        with self._lock:
            self._streams[video] = stream
        return stream

    def _save_job(self, context: AppContext, video: str, progress: Callable[[float], None]) -> None:
        with context.save_job() as archive:
            self._save_video(video, archive, progress)

    def _save_video(self, video: str, archive: Archive, progress: Callable[[float], None]) -> None:
        canonical = watch_url(video)
        with tempfile.TemporaryDirectory(prefix="sediment-youtube-") as tmp:
            params = download_params(Path(tmp), ffmpeg=self._ffmpeg)
            params["progress_hooks"] = [_progress_hook(progress)]
            with self._youtube_dl(params) as downloader:
                info = downloader.extract_info(canonical, download=True)
            if not info:
                raise RuntimeError(f"yt-dlp returned no information for {canonical}")
            _archive_download(archive, info, canonical)
        archive.commit()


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
