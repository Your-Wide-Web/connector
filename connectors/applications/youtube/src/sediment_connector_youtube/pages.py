"""Turns YouTube's page data and API answers into the plain data the UI shows.

YouTube changes its layouts often. The parsers are lenient: anything missing
is left out (a card without a view count, a video without suggestions) rather
than failing, and video cards are found wherever they are in a tree, so that a
reorganised page still yields them. Texts are English (see `web.LANGUAGE`).

Image URLs are returned as YouTube's; the connector rewrites them to its image
proxy (keys in `IMAGE_KEYS`) before they reach the browser.
"""

import json
import re
from collections.abc import Callable, Iterator, Mapping
from typing import Final
from urllib.parse import parse_qs, urlsplit

from sediment_connector import JSONValue
from sediment_connector_youtube.ids import is_video_id

type JSON = dict[str, JSONValue]
type ImageRewrite = Callable[[str], JSONValue]

IMAGE_KEYS: Final = frozenset({"thumbnail", "avatar", "banner"})
"""Keys whose values are image URLs, in everything returned here."""

_CARD_KEYS: Final = (
    "lockupViewModel",
    "videoRenderer",
    "compactVideoRenderer",
    "gridVideoRenderer",
)
_VERIFIED_BADGES: Final = frozenset(
    {"BADGE_STYLE_TYPE_VERIFIED", "BADGE_STYLE_TYPE_VERIFIED_ARTIST", "CHECK_CIRCLE_FILLED"}
)
_DURATION_RE: Final = re.compile(r"^(?:(\d+):)?(\d{1,2}):(\d{2})$")
_AGO_RE: Final = re.compile(
    r"(\d+)\s*(seconds?|secs?|minutes?|mins?|hours?|hrs?|days?|weeks?|wks?|months?|mos?"
    r"|years?|yrs?|s|m|h|d|w|y)\b",
    re.IGNORECASE,
)
_UNIT_SECONDS: Final = {
    "s": 1,
    "sec": 1,
    "second": 1,
    "m": 60,
    "min": 60,
    "minute": 60,
    "h": 3600,
    "hr": 3600,
    "hour": 3600,
    "d": 86400,
    "day": 86400,
    "w": 604800,
    "wk": 604800,
    "week": 604800,
    "mo": 2592000,
    "month": 2592000,
    "y": 31536000,
    "yr": 31536000,
    "year": 31536000,
}


# -- Reading YouTube's JSON ----------------------------------------------------


def get(value: object, *path: str | int) -> object:
    """`value[path[0]][path[1]]...`, or None as soon as a step is missing."""
    for step in path:
        if isinstance(step, str) and isinstance(value, Mapping):
            value = value.get(step)
        elif isinstance(step, int) and isinstance(value, list) and -len(value) <= step < len(value):
            value = value[step]
        else:
            return None
    return value


def string(value: object) -> str | None:
    """`value` if it is a non-empty string."""
    return value if isinstance(value, str) and value else None


def items(value: object) -> list[object]:
    """`value` if it is a list, else an empty one."""
    return value if isinstance(value, list) else []


def find(value: object, key: str) -> Iterator[object]:
    """Every value stored under `key`, anywhere in `value`, in document order."""
    if isinstance(value, Mapping):
        for name, child in value.items():
            if name == key:
                yield child
            yield from find(child, key)
    elif isinstance(value, list):
        for child in value:
            yield from find(child, key)


def first(value: object, key: str) -> object:
    """The first value stored under `key` anywhere in `value`, or None."""
    return next(find(value, key), None)


def text(value: object) -> str | None:
    """The text of YouTube's text objects (`simpleText`, `runs`, `content`) or of a string."""
    if isinstance(value, str):
        return value or None
    if not isinstance(value, Mapping):
        return None
    for key in ("simpleText", "content", "text"):
        found = value.get(key)
        if isinstance(found, str):
            return found or None
    runs = value.get("runs")
    if isinstance(runs, list):
        joined = "".join(str(get(run, "text") or "") for run in runs)
        return joined or None
    return None


def best_image(value: object) -> str | None:
    """The URL of the largest image of a `thumbnails` or `sources` list (or holder)."""
    if isinstance(value, Mapping):
        value = value.get("thumbnails") or value.get("sources")
    best: tuple[int, str] | None = None
    for image in items(value):
        url = get(image, "url")
        if not isinstance(url, str):
            continue
        width = get(image, "width")
        size = width if isinstance(width, int) else 0
        if best is None or size >= best[0]:
            best = (size, "https:" + url if url.startswith("//") else url)
    return best[1] if best else None


def token(value: object) -> str | None:
    """The continuation token of a continuation item or command, if any."""
    found = first(value, "continuationCommand")
    result = get(found, "token")
    if isinstance(result, str):
        return result
    result = get(first(value, "nextContinuationData"), "continuation")
    return result if isinstance(result, str) else None


def continuation_items(response: object) -> list[object]:
    """The items an API answer appends or reloads (`onResponseReceived...`)."""
    found: list[object] = []
    for key in (
        "onResponseReceivedActions",
        "onResponseReceivedCommands",
        "onResponseReceivedEndpoints",
    ):
        for action in items(get(response, key)):
            for name in ("appendContinuationItemsAction", "reloadContinuationItemsCommand"):
                found.extend(items(get(action, name, "continuationItems")))
    return found


# -- Numbers and dates -----------------------------------------------------------


def duration_seconds(value: str | None) -> int | None:
    """`"1:02:03"` → 3723."""
    match = _DURATION_RE.match((value or "").strip())
    if match is None:
        return None
    hours, minutes, seconds = (int(part) if part else 0 for part in match.groups())
    return hours * 3600 + minutes * 60 + seconds


def ago_seconds(value: str | None) -> int | None:
    """How long ago a relative date was: `"3 days ago"`, `"7h ago"`, `"Streamed 2 weeks ago"`."""
    if not value or "ago" not in value:
        return None
    match = _AGO_RE.search(value)
    if match is None:
        return None
    unit = match.group(2).lower()
    unit = unit.removesuffix("s") if len(unit) > 2 else unit
    seconds = _UNIT_SECONDS.get(unit)
    return int(match.group(1)) * seconds if seconds else None


def _count(value: str | None) -> int | None:
    digits = re.sub(r"[^0-9]", "", value or "")
    return int(digits) if digits else None


def _sized(url: str | None, size: int) -> str | None:
    """A channel avatar URL (`...=s900-c-k...`) asking for `size` pixels instead."""
    return re.sub(r"=s\d+-", f"=s{size}-", url, count=1) if url else None


def _abbreviate(value: str | None) -> str | None:
    """`"7.68 million subscribers"` → `"7.68M subscribers"`, as YouTube shows it."""
    if not value:
        return None
    for word, letter in ((" thousand", "K"), (" million", "M"), (" billion", "B")):
        value = value.replace(word, letter)
    return value


def _short_views(value: str | None) -> str | None:
    """`"1.2M views"` → `"1.2M"`; live counts (`"5K watching"`) are kept whole."""
    if not value:
        return None
    return value.removesuffix(" views").removesuffix(" view")


# -- Video cards ---------------------------------------------------------------


def card(renderer_key: str, renderer: object) -> JSON | None:
    """A video card from one of YouTube's video renderers; None for anything else."""
    if renderer_key == "lockupViewModel":
        return _lockup(renderer)
    if renderer_key in _CARD_KEYS:
        return _video_renderer(renderer)
    return None


def cards(tree: object) -> tuple[list[JSON], str | None]:
    """Every video card in `tree`, in order and without duplicates.

    Also returns the continuation token loading more of them, if any. Shorts
    are left out.
    """
    found: list[JSON] = []
    seen: set[str] = set()
    next_token: str | None = None

    def walk(value: object) -> None:
        nonlocal next_token
        if isinstance(value, Mapping):
            for key, child in value.items():
                if key in _CARD_KEYS:
                    parsed = card(key, child)
                    video = parsed.get("id") if parsed else None
                    if parsed and isinstance(video, str) and video not in seen:
                        seen.add(video)
                        found.append(parsed)
                elif key == "continuationItemRenderer":
                    next_token = token(child) or next_token
                elif key not in ("reelShelfRenderer", "shortsLockupViewModel", "reelItemRenderer"):
                    walk(child)
        elif isinstance(value, list):
            for child in value:
                walk(child)

    walk(tree)
    return found, next_token


def _lockup(lockup: object) -> JSON | None:
    if get(lockup, "contentType") != "LOCKUP_CONTENT_TYPE_VIDEO":
        return None
    video = get(lockup, "contentId")
    meta = get(lockup, "metadata", "lockupMetadataViewModel")
    title = text(get(meta, "title"))
    if not isinstance(video, str) or not is_video_id(video) or not title:
        return None
    image = get(lockup, "contentImage", "thumbnailViewModel")
    badges = [
        str(badge_text)
        for badge in find(get(image, "overlays"), "thumbnailBadgeViewModel")
        if isinstance(badge_text := get(badge, "text"), str)
    ]
    duration_text = next((badge for badge in badges if duration_seconds(badge) is not None), None)
    live = any(badge.upper() == "LIVE" for badge in badges)

    channel: JSON = {}
    avatar = get(meta, "image", "decoratedAvatarViewModel")
    if avatar is not None:
        channel["avatar"] = best_image(first(avatar, "image"))
        channel_id = get(first(avatar, "browseEndpoint"), "browseId")
        if isinstance(channel_id, str):
            channel["id"] = channel_id
    views: str | None = None
    published: str | None = None
    for part in find(get(meta, "metadata"), "metadataParts"):
        for item in items(part):
            content = text(get(item, "text"))
            if not content:
                continue
            label = str(get(item, "accessibilityLabel") or "")
            leading = get(item, "leadingIcon", "name")
            if leading == "PLAY_ARROW_OUTLINED" or label.endswith(("views", "view")):
                views = content
            elif "watching" in content:
                views, live = content, True
            elif ago_seconds(label or content) is not None or content.startswith(
                ("Streamed", "Premiere", "Scheduled")
            ):
                published = content
            elif "name" not in channel:
                channel["name"] = content
                channel["verified"] = get(item, "icon", "name") in _VERIFIED_BADGES or any(
                    name in _VERIFIED_BADGES for name in find(get(item, "text"), "imageName")
                )
    found: JSON = {
        "id": video,
        "title": title,
        "thumbnail": best_image(get(image, "image")) or default_thumbnail(video),
        "duration": duration_seconds(duration_text),
        "durationText": duration_text,
        "views": views,
        "published": published,
        "badges": [badge for badge in badges if badge != duration_text and badge.upper() != "LIVE"],
        "live": live,
    }
    if channel.get("name") or channel.get("id"):
        found["channel"] = channel
    return found


def _video_renderer(renderer: object) -> JSON | None:
    video = get(renderer, "videoId")
    title = text(get(renderer, "title"))
    if not isinstance(video, str) or not is_video_id(video) or not title:
        return None
    duration_text = text(get(renderer, "lengthText")) or text(
        first(get(renderer, "thumbnailOverlays"), "text")
    )
    if duration_seconds(duration_text) is None:
        duration_text = None
    owner = (
        get(renderer, "ownerText")
        or get(renderer, "longBylineText")
        or get(renderer, "shortBylineText")
    )
    channel: JSON = {}
    name = text(owner)
    if name:
        channel["name"] = name
    channel_id = get(first(owner, "browseEndpoint"), "browseId")
    if isinstance(channel_id, str):
        channel["id"] = channel_id
    avatar = best_image(
        get(
            renderer,
            "channelThumbnailSupportedRenderers",
            "channelThumbnailWithLinkRenderer",
            "thumbnail",
        )
        or get(renderer, "channelThumbnail")
    )
    if avatar:
        channel["avatar"] = avatar
    channel["verified"] = any(
        style in _VERIFIED_BADGES for style in find(get(renderer, "ownerBadges"), "style")
    )
    views_text = text(get(renderer, "shortViewCountText")) or text(get(renderer, "viewCountText"))
    live = bool(views_text and "watching" in views_text) or any(
        style == "BADGE_STYLE_TYPE_LIVE_NOW" for style in find(get(renderer, "badges"), "style")
    )
    snippet = text(first(get(renderer, "detailedMetadataSnippets"), "snippetText"))
    found: JSON = {
        "id": video,
        "title": title,
        "thumbnail": best_image(get(renderer, "thumbnail")) or default_thumbnail(video),
        "duration": duration_seconds(duration_text),
        "durationText": duration_text,
        "views": _short_views(views_text),
        "published": text(get(renderer, "publishedTimeText")),
        "badges": [
            label
            for badge in items(get(renderer, "badges"))
            if (label := text(get(badge, "metadataBadgeRenderer", "label")))
            and get(badge, "metadataBadgeRenderer", "style") != "BADGE_STYLE_TYPE_LIVE_NOW"
        ],
        "live": live,
    }
    if snippet:
        found["snippet"] = snippet
    if channel.get("name") or channel.get("id"):
        found["channel"] = channel
    return found


def default_thumbnail(video: str) -> str:
    """YouTube's 16:9 thumbnail of a video, available for every video."""
    return f"https://i.ytimg.com/vi/{video}/mqdefault.jpg"


# -- Rich text -------------------------------------------------------------------


def rich_text(value: object) -> JSON | None:
    """An attributed text (description, comment): its text and its links.

    Links are `{start, length}` (UTF-16 offsets, as YouTube gives them, for the
    browser to slice) plus one of: `url` (outside YouTube), `video` with
    optional `seconds`, `seconds` alone (a time in the current video),
    `channel`, or `search` (hashtags).
    """
    content = get(value, "content")
    if not isinstance(content, str):
        return None
    links: list[JSONValue] = []
    for run in items(get(value, "commandRuns")):
        start, length = get(run, "startIndex"), get(run, "length")
        command = get(run, "onTap", "innertubeCommand")
        if not isinstance(start, int) or not isinstance(length, int) or command is None:
            continue
        target = _link_target(command)
        if target:
            links.append({"start": start, "length": length, **target})
    return {"text": content, "links": links}


def _link_target(command: object) -> JSON | None:
    url = get(command, "urlEndpoint", "url")
    if isinstance(url, str):
        parts = urlsplit(url)
        if parts.path == "/redirect":
            url = parse_qs(parts.query).get("q", [url])[0]
        return {"url": url} if url.startswith(("https://", "http://")) else None
    watch = get(command, "watchEndpoint")
    if watch is not None:
        video = get(watch, "videoId")
        seconds = get(watch, "startTimeSeconds")
        target: JSON = {}
        if isinstance(video, str) and is_video_id(video):
            target["video"] = video
        if isinstance(seconds, int):
            target["seconds"] = seconds
        return target or None
    browse = get(command, "browseEndpoint", "browseId")
    if isinstance(browse, str):
        if browse.startswith("UC"):
            return {"channel": browse}
        path = get(command, "commandMetadata", "webCommandMetadata", "url")
        if isinstance(path, str) and path.startswith("/hashtag/"):
            return {"search": "#" + path.removeprefix("/hashtag/")}
    return None


# -- Watch page --------------------------------------------------------------------


def watch(initial_data: object, player: object) -> JSON:
    """Everything the watch page shows about a video, besides the stream itself."""
    details = get(player, "videoDetails")
    micro = get(player, "microformat", "playerMicroformatRenderer")
    results = get(initial_data, "contents", "twoColumnWatchNextResults")
    contents = get(results, "results", "results", "contents")
    primary = first(contents, "videoPrimaryInfoRenderer")
    secondary = first(contents, "videoSecondaryInfoRenderer")
    owner = get(secondary, "owner", "videoOwnerRenderer")

    video = get(details, "videoId")
    title = text(get(primary, "title")) or text(get(details, "title"))
    view_renderer = get(primary, "viewCount", "videoViewCountRenderer")
    length = get(details, "lengthSeconds")
    status = get(player, "playabilityStatus", "status")

    channel: JSON = {
        "id": string(get(first(owner, "browseEndpoint"), "browseId"))
        or string(get(details, "channelId")),
        "name": text(get(owner, "title")) or string(get(details, "author")),
        "avatar": best_image(get(owner, "thumbnail")),
        "subscribers": text(get(owner, "subscriberCountText")),
        "verified": any(style in _VERIFIED_BADGES for style in find(get(owner, "badges"), "style")),
    }
    description = rich_text(get(secondary, "attributedDescription"))
    if description is None:
        short = get(details, "shortDescription")
        description = {"text": short if isinstance(short, str) else "", "links": []}

    comments_section = next(
        (
            section
            for section in find(contents, "itemSectionRenderer")
            if get(section, "sectionIdentifier") == "comment-item-section"
        ),
        None,
    )
    related, related_next = cards(get(results, "secondaryResults"))
    return {
        "id": video if isinstance(video, str) else None,
        "title": title,
        "thumbnail": best_image(get(details, "thumbnail")),
        "channel": channel,
        "duration": int(length) if isinstance(length, str) and length.isdigit() else None,
        "views": text(get(view_renderer, "viewCount")),
        "viewsShort": text(get(view_renderer, "extraShortViewCount")),
        "date": text(get(primary, "dateText")),
        "published": text(get(primary, "relativeDateText")),
        "publishDate": string(get(micro, "publishDate"))
        if isinstance(get(micro, "publishDate"), str)
        else None,
        "likes": _likes(primary),
        "description": description,
        "live": get(details, "isLive") is True,
        "playable": status in (None, "OK"),
        "reason": text(get(player, "playabilityStatus", "reason")),
        "commentsToken": token(comments_section),
        "related": list(related),
        "relatedNext": related_next,
    }


def _likes(primary: object) -> str | None:
    like = first(primary, "likeButtonViewModel")
    title = get(first(like, "defaultButtonViewModel"), "buttonViewModel", "title")
    if isinstance(title, str) and title and title != "Like":
        return title
    return None


# -- Comments ----------------------------------------------------------------------


def comments(response: object) -> JSON:
    """A page of comments or replies from a `next` API answer."""
    entities: dict[str, object] = {}
    for mutation in items(get(response, "frameworkUpdates", "entityBatchUpdate", "mutations")):
        key, payload = get(mutation, "entityKey"), get(mutation, "payload")
        if isinstance(key, str) and isinstance(payload, Mapping):
            entities[key] = next(iter(payload.values()), None)

    count: str | None = None
    sort: list[JSONValue] = []
    found: list[JSONValue] = []
    next_token: str | None = None
    for item in continuation_items(response):
        header = get(item, "commentsHeaderRenderer")
        if header is not None:
            count = text(get(header, "countText"))
            if count:
                count = count.removesuffix(" Comments").removesuffix(" Comment")
            for option in items(first(header, "subMenuItems")):
                label, option_token = get(option, "title"), token(option)
                if isinstance(label, str) and option_token:
                    sort.append(
                        {
                            "label": label,
                            "token": option_token,
                            "selected": get(option, "selected") is True,
                        }
                    )
            continue
        thread = get(item, "commentThreadRenderer")
        view = (
            get(thread, "commentViewModel", "commentViewModel")
            if thread
            else get(item, "commentViewModel")
        )
        if view is not None:
            parsed = _comment(view, entities)
            if parsed is not None:
                replies = get(thread, "replies", "commentRepliesRenderer")
                parsed["repliesToken"] = token(replies) if replies is not None else None
                found.append(parsed)
            continue
        if get(item, "continuationItemRenderer") is not None:
            next_token = token(item)
    return {"count": count, "sort": sort, "comments": found, "next": next_token}


def _comment(view: object, entities: Mapping[str, object]) -> JSON | None:
    key = get(view, "commentKey")
    entity = entities.get(key) if isinstance(key, str) else None
    properties = get(entity, "properties")
    if properties is None:
        return None
    author = get(entity, "author")
    toolbar = get(entity, "toolbar")
    state_key = get(view, "toolbarStateKey")
    state = entities.get(state_key) if isinstance(state_key, str) else None
    replies = _count(str(get(toolbar, "replyCount") or ""))
    return {
        "id": string(get(properties, "commentId")),
        "text": rich_text(get(properties, "content")) or {"text": "", "links": []},
        "published": string(get(properties, "publishedTime")),
        "likes": string(get(toolbar, "likeCountNotliked")),
        "replies": replies or 0,
        "pinned": text(get(view, "pinnedText")),
        "hearted": get(state, "heartState") == "TOOLBAR_HEART_STATE_HEARTED",
        "author": {
            "id": string(get(author, "channelId")),
            "name": string(get(author, "displayName")),
            "avatar": string(get(author, "avatarThumbnailUrl")),
            "verified": get(author, "isVerified") is True,
            "creator": get(author, "isCreator") is True,
        },
    }


# -- Channel page --------------------------------------------------------------------


def channel(initial_data: object) -> JSON:
    """A channel page: its header and the videos of its Videos tab."""
    meta = get(initial_data, "metadata", "channelMetadataRenderer")
    header = get(initial_data, "header")
    selected = next(
        (
            tab
            for tab in find(get(initial_data, "contents"), "tabRenderer")
            if get(tab, "selected") is True
        ),
        None,
    )
    videos, next_token = cards(get(selected, "content"))
    handle = next(
        (
            content
            for part in find(header, "metadataParts")
            for item in items(part)
            if isinstance(content := text(get(item, "text")), str) and content.startswith("@")
        ),
        None,
    )
    counts = next(
        (
            label
            for label in find(header, "accessibilityLabel")
            if isinstance(label, str) and "subscriber" in label
        ),
        "",
    )
    subscribers = next((part for part in counts.split(", ") if "subscriber" in part), None)
    video_count = next((part for part in counts.split(", ") if part.endswith("videos")), None)
    return {
        "id": string(get(meta, "externalId")),
        "name": string(get(meta, "title")) or text(first(header, "title")),
        "handle": handle,
        "avatar": _sized(
            best_image(get(meta, "avatar"))
            or best_image(first(first(header, "avatarViewModel"), "image")),
            176,
        ),
        "banner": best_image(first(first(header, "imageBannerViewModel"), "image")),
        "subscribers": _abbreviate(subscribers),
        "videoCount": _abbreviate(video_count),
        "description": string(get(meta, "description")) or "",
        "videos": list(videos),
        "next": next_token,
    }


# -- Search and images -------------------------------------------------------------


def suggestions(body: str) -> list[str]:
    """Search suggestions from YouTube's suggestion service (a JSONP answer)."""
    start, end = body.find("["), body.rfind("]")
    if start < 0 or end < start:
        return []
    try:
        value = json.loads(body[start : end + 1])
    except ValueError:
        return []
    return [
        suggestion for entry in items(get(value, 1)) if isinstance(suggestion := get(entry, 0), str)
    ]


def rewrite_images(value: JSONValue, rewrite: ImageRewrite) -> JSONValue:
    """`value` with every image URL (under `IMAGE_KEYS`) passed through `rewrite`."""
    if isinstance(value, dict):
        return {
            key: rewrite(child)
            if key in IMAGE_KEYS and isinstance(child, str)
            else rewrite_images(child, rewrite)
            for key, child in value.items()
        }
    if isinstance(value, list):
        return [rewrite_images(child, rewrite) for child in value]
    return value
