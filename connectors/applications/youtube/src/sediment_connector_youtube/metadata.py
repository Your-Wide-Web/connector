"""The public facts about a video that may be saved or shown.

Allowlist, not a denylist: yt-dlp's info dict also holds signed media URLs
that embed the requester's IP address, HTTP headers and cookies. Only the
public facts below are kept, both in the archive and in API responses.
"""

import re
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Final

from sediment_connector import JSONValue

PUBLIC_FIELDS: Final = (
    "id",
    "title",
    "description",
    "channel",
    "channel_id",
    "channel_url",
    "uploader",
    "uploader_id",
    "uploader_url",
    "upload_date",
    "timestamp",
    "duration",
    "language",
    "tags",
    "categories",
    "chapters",
    "width",
    "height",
    "fps",
    "ext",
    "license",
    "age_limit",
    "live_status",
    "view_count",
    "like_count",
)
_CHAPTER_FIELDS: Final = ("start_time", "end_time", "title")


def public_metadata(info: Mapping[str, object], canonical_url: str) -> dict[str, JSONValue]:
    """The allowlisted public facts of a yt-dlp info dict. See `PUBLIC_FIELDS`."""
    metadata: dict[str, JSONValue] = {"webpage_url": canonical_url}
    for field in PUBLIC_FIELDS:
        value = info.get(field)
        if field == "chapters":
            chapters = _chapters(value)
            if chapters:
                metadata[field] = chapters
        elif isinstance(value, str | int | float | bool):
            metadata[field] = value
        elif isinstance(value, list) and all(isinstance(item, str) for item in value):
            metadata[field] = list(value)
    return metadata


def published_at(info: Mapping[str, object]) -> datetime | None:
    """Publication time from `timestamp` (epoch seconds), else `upload_date` (YYYYMMDD)."""
    timestamp = info.get("timestamp")
    if isinstance(timestamp, int | float) and not isinstance(timestamp, bool):
        return datetime.fromtimestamp(timestamp, UTC)
    upload_date = info.get("upload_date")
    if isinstance(upload_date, str) and re.fullmatch(r"\d{8}", upload_date):
        return datetime.strptime(upload_date, "%Y%m%d").replace(tzinfo=UTC)
    return None


def _chapters(value: object) -> list[JSONValue]:
    if not isinstance(value, list):
        return []
    chapters: list[JSONValue] = []
    for chapter in value:
        if isinstance(chapter, Mapping):
            chapters.append(
                {
                    field: chapter[field]
                    for field in _CHAPTER_FIELDS
                    if isinstance(chapter.get(field), str | int | float)
                }
            )
    return chapters
