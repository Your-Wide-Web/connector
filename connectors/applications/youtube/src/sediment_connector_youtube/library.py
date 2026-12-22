"""The user's own YouTube data, kept on the box: history, likes, dislikes, subscriptions.

Nothing here is sent to YouTube. It lives in an SQLite database in the app's
data directory (`/data` inside Sediment), never in the `.sediment` archive,
which only holds public content.

Videos are stored as the cards the UI shows (title, channel, thumbnail...), so
the history and liked lists render without asking YouTube again.
"""

import json
import sqlite3
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Final
from urllib.parse import parse_qs, urlsplit

from sediment_connector import JSONValue
from sediment_connector_youtube.ids import is_video_id
from sediment_connector_youtube.pages import default_thumbnail
from sediment_connector_youtube.upstream import is_image_url

type JSON = dict[str, JSONValue]

FILE_NAME: Final = "library.sqlite3"

HISTORY_LIMIT: Final = 5000
"""Oldest history entries beyond this many are forgotten."""

_SCHEMA: Final = """
CREATE TABLE IF NOT EXISTS videos (
    id TEXT PRIMARY KEY,
    card TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS history (
    video_id TEXT PRIMARY KEY REFERENCES videos (id),
    watched_at REAL NOT NULL,
    position REAL NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS history_by_time ON history (watched_at);
CREATE TABLE IF NOT EXISTS likes (
    video_id TEXT PRIMARY KEY REFERENCES videos (id),
    liked_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS dislikes (
    video_id TEXT PRIMARY KEY,
    disliked_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS subscriptions (
    channel_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    avatar TEXT,
    subscribed_at REAL NOT NULL
);
"""

_CARD_FIELDS: Final = ("id", "title", "thumbnail", "duration", "durationText", "channel")
"""What is kept of a video card: its stable facts, not views or relative dates."""

_CHANNEL_FIELDS: Final = ("id", "name", "avatar", "verified")


def clean_card(card: JSON) -> JSON:
    """The stable facts of a card sent by the UI, without anything else it may hold.

    Image URLs are kept only if they are YouTube's (possibly as proxied by the
    app); a missing thumbnail is replaced by YouTube's default one.
    """
    video = card.get("id")
    if not isinstance(video, str) or not is_video_id(video):
        raise ValueError("a card needs a valid video id")
    kept: JSON = {key: card[key] for key in _CARD_FIELDS if key in card}
    kept["thumbnail"] = youtube_image(card.get("thumbnail")) or default_thumbnail(video)
    channel = card.get("channel")
    if isinstance(channel, dict):
        owner: JSON = {key: channel[key] for key in _CHANNEL_FIELDS if key in channel}
        owner["avatar"] = youtube_image(channel.get("avatar"))
        kept["channel"] = owner
    else:
        kept.pop("channel", None)
    return kept


def youtube_image(value: object) -> str | None:
    """The YouTube image URL in `value`, given directly or as an app image URL."""
    if not isinstance(value, str):
        return None
    parts = urlsplit(value)
    if parts.path.endswith("api/images") and not parts.scheme:
        value = parse_qs(parts.query).get("url", [""])[0]
    return value if is_image_url(value) else None


class Library:
    """The user database. Safe to use from several threads."""

    def __init__(self, data_dir: Path) -> None:
        data_dir.mkdir(parents=True, exist_ok=True)
        self._path = data_dir / FILE_NAME
        self._lock = threading.Lock()
        with self._connect() as db:
            db.executescript(_SCHEMA)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            db = sqlite3.connect(self._path)
            try:
                with db:
                    yield db
            finally:
                db.close()

    # -- History ---------------------------------------------------------------

    def record_watch(self, card: JSON, position: float) -> None:
        """Note that the video of `card` was watched up to `position` seconds."""
        card = clean_card(card)
        video = card["id"]
        with self._connect() as db:
            _store_card(db, card)
            db.execute(
                "INSERT INTO history (video_id, watched_at, position) VALUES (?, ?, ?)"
                " ON CONFLICT (video_id) DO UPDATE SET"
                " watched_at = excluded.watched_at, position = excluded.position",
                (video, time.time(), max(0.0, position)),
            )
            db.execute(
                "DELETE FROM history WHERE video_id NOT IN"
                " (SELECT video_id FROM history ORDER BY watched_at DESC LIMIT ?)",
                (HISTORY_LIMIT,),
            )

    def history(self, limit: int = 200, offset: int = 0) -> list[JSON]:
        """Watched videos, most recent first, with `watchedAt` and `position`."""
        with self._connect() as db:
            rows = db.execute(
                "SELECT v.card, h.watched_at, h.position FROM history h"
                " JOIN videos v ON v.id = h.video_id"
                " ORDER BY h.watched_at DESC LIMIT ? OFFSET ?",
                (limit, offset),
            ).fetchall()
        return [{**json.loads(card), "watchedAt": at, "position": pos} for card, at, pos in rows]

    def positions(self, videos: list[str]) -> dict[str, float]:
        """Where each of `videos` was left, for those in the history."""
        if not videos:
            return {}
        marks = ",".join("?" * len(videos))
        with self._connect() as db:
            rows = db.execute(
                f"SELECT video_id, position FROM history WHERE video_id IN ({marks})", videos
            ).fetchall()
        return {video: position for video, position in rows}

    def forget(self, video: str | None = None) -> None:
        """Remove one video from the history, or the whole history."""
        with self._connect() as db:
            if video is None:
                db.execute("DELETE FROM history")
            else:
                db.execute("DELETE FROM history WHERE video_id = ?", (video,))

    # -- Likes -------------------------------------------------------------------

    def like(self, card: JSON) -> None:
        """Add the video of `card` to the liked videos."""
        card = clean_card(card)
        video = card["id"]
        with self._connect() as db:
            _store_card(db, card)
            db.execute(
                "INSERT OR IGNORE INTO likes (video_id, liked_at) VALUES (?, ?)",
                (video, time.time()),
            )
            db.execute("DELETE FROM dislikes WHERE video_id = ?", (video,))

    def unlike(self, video: str) -> None:
        """Remove a video from the liked videos."""
        with self._connect() as db:
            db.execute("DELETE FROM likes WHERE video_id = ?", (video,))

    def liked(self) -> list[JSON]:
        """Liked videos, most recent first."""
        with self._connect() as db:
            rows = db.execute(
                "SELECT v.card, l.liked_at FROM likes l JOIN videos v ON v.id = l.video_id"
                " ORDER BY l.liked_at DESC"
            ).fetchall()
        return [{**json.loads(card), "likedAt": at} for card, at in rows]

    def is_liked(self, video: str) -> bool:
        """Whether a video is in the liked videos."""
        with self._connect() as db:
            row = db.execute("SELECT 1 FROM likes WHERE video_id = ?", (video,)).fetchone()
        return row is not None

    # -- Dislikes ----------------------------------------------------------------

    def dislike(self, video: str) -> None:
        """Dislike a video: it no longer shows in the home feed. Removes a like."""
        with self._connect() as db:
            db.execute(
                "INSERT OR IGNORE INTO dislikes (video_id, disliked_at) VALUES (?, ?)",
                (video, time.time()),
            )
            db.execute("DELETE FROM likes WHERE video_id = ?", (video,))

    def undislike(self, video: str) -> None:
        """Remove a dislike."""
        with self._connect() as db:
            db.execute("DELETE FROM dislikes WHERE video_id = ?", (video,))

    def disliked(self) -> set[str]:
        """Ids of the disliked videos."""
        with self._connect() as db:
            rows = db.execute("SELECT video_id FROM dislikes").fetchall()
        return {video for (video,) in rows}

    # -- Subscriptions -----------------------------------------------------------

    def subscribe(self, channel: str, name: str, avatar: str | None) -> None:
        """Subscribe to a channel (or refresh its name and avatar)."""
        with self._connect() as db:
            db.execute(
                "INSERT INTO subscriptions (channel_id, name, avatar, subscribed_at)"
                " VALUES (?, ?, ?, ?) ON CONFLICT (channel_id) DO UPDATE SET"
                " name = excluded.name, avatar = COALESCE(excluded.avatar, avatar)",
                (channel, name, youtube_image(avatar), time.time()),
            )

    def unsubscribe(self, channel: str) -> None:
        """Unsubscribe from a channel."""
        with self._connect() as db:
            db.execute("DELETE FROM subscriptions WHERE channel_id = ?", (channel,))

    def subscriptions(self) -> list[JSON]:
        """Subscribed channels, by name."""
        with self._connect() as db:
            rows = db.execute(
                "SELECT channel_id, name, avatar FROM subscriptions ORDER BY name COLLATE NOCASE"
            ).fetchall()
        return [{"id": channel, "name": name, "avatar": avatar} for channel, name, avatar in rows]

    def is_subscribed(self, channel: str) -> bool:
        """Whether the user subscribed to a channel."""
        with self._connect() as db:
            row = db.execute(
                "SELECT 1 FROM subscriptions WHERE channel_id = ?", (channel,)
            ).fetchone()
        return row is not None


def _store_card(db: sqlite3.Connection, card: JSON) -> None:
    db.execute(
        "INSERT INTO videos (id, card) VALUES (?, ?)"
        " ON CONFLICT (id) DO UPDATE SET card = excluded.card",
        (card["id"], json.dumps(card, ensure_ascii=False)),
    )
