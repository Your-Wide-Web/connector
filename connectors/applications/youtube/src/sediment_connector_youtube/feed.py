"""The home feed, built on the box.

Signed out, YouTube has no home feed to give. This one is made of what the
user chose locally, and nothing about them is sent to YouTube beyond the
public pages fetched:

- the latest uploads of subscribed channels (their Videos tab);
- the videos YouTube suggests next to what was watched or liked recently.

Chips filter the feed, like YouTube's: All, Subscriptions, the channels that
appear most, Recently uploaded, Watched, New to you.
"""

import logging
from collections import Counter
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from typing import Final

from sediment_connector import JSONValue
from sediment_connector_youtube import pages
from sediment_connector_youtube.cache import TtlCache
from sediment_connector_youtube.library import Library
from sediment_connector_youtube.web import YouTubeWeb

type JSON = dict[str, JSONValue]

log = logging.getLogger(__name__)

SEEDS_FROM_HISTORY: Final = 8
"""Recently watched videos whose suggestions make the feed."""
SEEDS_FROM_LIKES: Final = 4
"""Recently liked videos whose suggestions make the feed."""
SUGGESTIONS_PER_SEED: Final = 12
MAX_CHANNELS: Final = 40
"""Subscribed channels fetched for the feed (all are listed on their page)."""
UPLOADS_PER_CHANNEL: Final = 12
RECENT_SECONDS: Final = 7 * 86400
"""What "Recently uploaded" means."""
SUBSCRIPTION_UPLOAD_SECONDS: Final = 30 * 86400
"""Uploads from subscriptions older than this only show under the Subscriptions chip."""
CHANNEL_CHIPS: Final = 6
WORKERS: Final = 6
CACHE_SECONDS: Final = 1800.0
"""How long the suggestions of a video and the uploads of a channel are reused."""


class Feed:
    """Builds the home feed from a `Library`, fetching pages through `YouTubeWeb`."""

    def __init__(self, web: YouTubeWeb, related: Callable[[str], list[JSON]]) -> None:
        self._web = web
        self._related = related
        self._uploads: TtlCache[str, tuple[JSONValue, list[JSON]]] = TtlCache(CACHE_SECONDS, 256)

    def uploads(self, channel: JSON) -> list[JSON]:
        """The latest uploads of a subscribed channel (`{id, name, avatar}`)."""
        channel_id = str(channel["id"])

        def compute(key: str) -> tuple[JSONValue, list[JSON]]:
            page = pages.channel(self._web.page(f"/channel/{key}/videos").initial_data)
            videos = page["videos"]
            return page.get("avatar"), (
                [video for video in videos if isinstance(video, dict)]
                if isinstance(videos, list)
                else []
            )

        avatar, found = self._uploads.get(channel_id, compute)
        owner: JSON = {
            "id": channel_id,
            "name": channel.get("name"),
            # Subscriptions made without an avatar get the channel page's.
            "avatar": channel.get("avatar") or avatar,
        }
        return [{**video, "channel": owner} for video in found[:UPLOADS_PER_CHANNEL]]

    def home(self, library: Library, chip: str = "all") -> JSON:
        """The feed: `{chips, items, empty}`, filtered by `chip`."""
        history = library.history(limit=50)
        liked = library.liked()[:SEEDS_FROM_LIKES]
        subscriptions = library.subscriptions()
        seeds = _unique_ids([*history[:SEEDS_FROM_HISTORY], *liked])

        with ThreadPoolExecutor(WORKERS) as pool:
            suggested = list(pool.map(self._safe_related, seeds))
            uploaded = list(pool.map(self._safe_uploads, subscriptions[:MAX_CHANNELS]))

        uploads = sorted(
            (video for videos in uploaded for video in videos),
            key=lambda video: _age(video) or 0,
        )
        suggestions = list(_round_robin([videos[:SUGGESTIONS_PER_SEED] for videos in suggested]))
        recent_uploads = [
            video for video in uploads if (_age(video) or 0) < SUBSCRIPTION_UPLOAD_SECONDS
        ]
        everything = _unique(
            _interleave(recent_uploads, suggestions), exclude={*seeds, *library.disliked()}
        )

        channels = Counter(
            str(channel_id)
            for video in everything
            if (channel_id := pages.get(video, "channel", "id")) is not None
        )
        names = {
            str(pages.get(video, "channel", "id")): str(pages.get(video, "channel", "name"))
            for video in everything
            if pages.get(video, "channel", "name")
        }
        known = {str(pages.get(video, "channel", "id")) for video in history} | {
            str(channel["id"]) for channel in subscriptions
        }
        chips: list[tuple[str, str, list[JSON]]] = [("all", "All", everything)]
        if subscriptions:
            chips.append(("subscriptions", "Subscriptions", _unique(uploads)))
        for channel_id, count in channels.most_common(CHANNEL_CHIPS):
            if count > 1 and channel_id in names:
                chips.append(
                    (
                        f"channel:{channel_id}",
                        names[channel_id],
                        [v for v in everything if pages.get(v, "channel", "id") == channel_id],
                    )
                )
        recent = sorted(
            (video for video in everything if (_age(video) or RECENT_SECONDS) < RECENT_SECONDS),
            key=lambda video: _age(video) or 0,
        )
        if recent:
            chips.append(("recent", "Recently uploaded", recent))
        if history:
            chips.append(("watched", "Watched", history))
        new_to_you = [v for v in everything if pages.get(v, "channel", "id") not in known]
        if new_to_you and len(new_to_you) < len(everything):
            chips.append(("new", "New to you", new_to_you))

        selected = next((entry for entry in chips if entry[0] == chip), chips[0])
        return {
            "chips": [
                {"id": key, "label": label, "selected": key == selected[0]}
                for key, label, _videos in chips
            ],
            "items": list(selected[2]),
            "empty": not history and not liked and not subscriptions,
        }

    def _safe_related(self, video: str) -> list[JSON]:
        try:
            return self._related(video)
        except Exception:  # A failing seed must not break the feed.
            log.warning("suggestions of %s failed", video, exc_info=True)
            return []

    def _safe_uploads(self, channel: JSON) -> list[JSON]:
        try:
            return self.uploads(channel)
        except Exception:  # A failing channel must not break the feed.
            log.warning("uploads of %s failed", channel.get("id"), exc_info=True)
            return []


def _age(video: JSON) -> int | None:
    published = video.get("published")
    return pages.ago_seconds(published) if isinstance(published, str) else None


def _unique_ids(videos: Iterable[JSON]) -> list[str]:
    seen: list[str] = []
    for video in videos:
        video_id = video.get("id")
        if isinstance(video_id, str) and video_id not in seen:
            seen.append(video_id)
    return seen


def _unique(videos: Iterable[JSON], exclude: set[str] | None = None) -> list[JSON]:
    seen = set(exclude or ())
    found: list[JSON] = []
    for video in videos:
        video_id = video.get("id")
        if isinstance(video_id, str) and video_id not in seen:
            seen.add(video_id)
            found.append(video)
    return found


def _round_robin(lists: list[list[JSON]]) -> Iterable[JSON]:
    for index in range(max((len(videos) for videos in lists), default=0)):
        for videos in lists:
            if index < len(videos):
                yield videos[index]


def _interleave(uploads: list[JSON], suggestions: list[JSON]) -> Iterable[JSON]:
    """One upload from subscriptions, then two suggestions, and so on."""
    upload_iter, suggestion_iter = iter(uploads), iter(suggestions)
    while True:
        batch = [
            *(video for video in [next(upload_iter, None)] if video is not None),
            *(
                video
                for video in [next(suggestion_iter, None), next(suggestion_iter, None)]
                if video is not None
            ),
        ]
        if not batch:
            return
        yield from batch
