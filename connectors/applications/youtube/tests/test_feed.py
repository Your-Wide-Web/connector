"""The home feed built on the box."""

from pathlib import Path
from typing import Any, cast

import youtube_data as yt

from sediment_connector_youtube import pages
from sediment_connector_youtube.feed import Feed
from sediment_connector_youtube.library import Library
from sediment_connector_youtube.web import Page

SUB_CHANNEL = "UCsubscribedchannel0000a"


class FakeWeb:
    """Serves the Videos tab of any channel."""

    def __init__(self) -> None:
        self.paths: list[str] = []

    def page(self, path: str, params: object = None) -> Page:
        self.paths.append(path)
        return Page(yt.channel_page(), {})


def related_of(video: str) -> Any:
    if video == yt.VIDEO:
        return [
            pages.card(key, value)
            for item in [
                yt.lockup(
                    "aaaaaaaaaaa",
                    "Suggested A",
                    channel="Chan A",
                    channel_id="UCaaaaaaaaaaaaaaaaaaaaaa",
                ),
                yt.lockup(
                    "bbbbbbbbbbb",
                    "Suggested B",
                    channel="Chan A",
                    channel_id="UCaaaaaaaaaaaaaaaaaaaaaa",
                    published="1 year ago",
                ),
                yt.lockup(yt.VIDEO, "The seed itself"),
            ]
            for key, value in item.items()
        ]
    raise OSError("unreachable")


def card(video: str) -> Any:
    return {"id": video, "title": video, "channel": {"id": yt.CHANNEL, "name": "Rick"}}


def test_an_empty_library_gives_an_empty_feed(tmp_path: Path) -> None:
    feed: Any = Feed(cast(Any, FakeWeb()), related_of).home(Library(tmp_path))

    assert feed["empty"] is True
    assert feed["items"] == []


def test_the_feed_mixes_subscription_uploads_and_suggestions(tmp_path: Path) -> None:
    library = Library(tmp_path)
    library.record_watch(card(yt.VIDEO), 30)
    library.record_watch(card(yt.OTHER), 30)  # Its suggestions fail: ignored.
    library.subscribe(SUB_CHANNEL, "Subscribed", None)
    web = FakeWeb()

    feed: Any = Feed(cast(Any, web), related_of).home(library)

    ids = [video["id"] for video in feed["items"]]
    # Watched videos (the seeds) are left out, even as recent uploads; the
    # 2-month-old upload only shows under the Subscriptions chip.
    assert ids == ["aaaaaaaaaaa", "bbbbbbbbbbb"]
    assert web.paths == [f"/channel/{SUB_CHANNEL}/videos"]
    labels = [chip["label"] for chip in feed["chips"]]
    assert labels[:2] == ["All", "Subscriptions"]
    assert "Chan A" in labels
    assert "Watched" in labels


def test_subscription_uploads_carry_the_channel(tmp_path: Path) -> None:
    library = Library(tmp_path)
    library.subscribe(SUB_CHANNEL, "Subscribed", None)

    feed: Any = Feed(cast(Any, FakeWeb()), related_of).home(library, "subscriptions")

    items = feed["items"]
    assert [video["id"] for video in items] == [yt.VIDEO, yt.OTHER]
    # Subscribed without an avatar: the channel page's is used.
    assert items[0]["channel"] == {
        "id": SUB_CHANNEL,
        "name": "Subscribed",
        "avatar": "https://yt3.googleusercontent.com/a=s176-c-k-no-rj",
    }


def test_disliked_videos_never_show(tmp_path: Path) -> None:
    library = Library(tmp_path)
    library.record_watch(card(yt.VIDEO), 30)
    library.dislike("aaaaaaaaaaa")

    feed: Any = Feed(cast(Any, FakeWeb()), related_of).home(library)

    assert [video["id"] for video in feed["items"]] == ["bbbbbbbbbbb"]


def test_chips_filter_the_feed(tmp_path: Path) -> None:
    library = Library(tmp_path)
    library.record_watch(card(yt.VIDEO), 30)
    feed: Any = Feed(cast(Any, FakeWeb()), related_of)

    watched: Any = feed.home(library, "watched")
    recent: Any = feed.home(library, "recent")

    assert [video["id"] for video in watched["items"]] == [yt.VIDEO]
    assert [video["id"] for video in recent["items"]] == ["aaaaaaaaaaa"]
    selected = [chip["id"] for chip in recent["chips"] if chip["selected"]]
    assert selected == ["recent"]
