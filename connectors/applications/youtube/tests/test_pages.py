"""The parsers of YouTube's page data, on made-up data shaped like YouTube's."""

from typing import Any

import pytest
import youtube_data as yt

from sediment_connector_youtube import pages
from sediment_connector_youtube.web import YouTubeError, parse_page


def test_cards_from_suggestions_with_channel_views_date_and_badges() -> None:
    found, next_token = pages.cards(yt.watch_page()["contents"])

    assert [card["id"] for card in found] == [yt.OTHER, yt.THIRD]
    assert next_token == "related-2"
    assert found[0] == {
        "id": yt.OTHER,
        "title": "Gangnam Style",
        "thumbnail": yt.THUMB.format(yt.OTHER),
        "duration": 213,
        "durationText": "3:33",
        "views": "1.2M",
        "published": "3 days ago",
        "badges": [],
        "live": False,
        "channel": {"avatar": yt.AVATAR, "id": yt.CHANNEL, "name": "officialpsy", "verified": True},
    }


def test_cards_from_search_results_skip_shorts_and_keep_snippets() -> None:
    found, next_token = pages.cards(yt.search_page()["contents"])

    assert [card["id"] for card in found] == [yt.VIDEO, yt.OTHER]
    assert next_token == "search-2"
    first = found[0]
    assert first["duration"] == 3723
    assert first["views"] == "889K"
    assert first["published"] == "8 hours ago"
    assert first["snippet"] == "A snippet."
    assert first["badges"] == ["4K"]
    assert first["channel"] == {
        "name": "Some Channel",
        "id": yt.OTHER_CHANNEL,
        "avatar": yt.AVATAR,
        "verified": True,
    }


def test_cards_are_not_repeated_and_broken_ones_are_skipped() -> None:
    tree = [
        yt.lockup(yt.VIDEO, "One"),
        yt.lockup(yt.VIDEO, "One again"),
        {"lockupViewModel": {"contentId": "short", "contentType": "LOCKUP_CONTENT_TYPE_VIDEO"}},
        {"videoRenderer": {"videoId": yt.OTHER}},
    ]

    found, _next = pages.cards(tree)

    assert [card["title"] for card in found] == ["One"]


def test_watch_page_details() -> None:
    details: Any = pages.watch(yt.watch_page(), yt.player())

    assert details["id"] == yt.VIDEO
    assert details["title"] == "Never Gonna Give You Up"
    assert details["duration"] == 213
    assert details["views"] == "1,234,567 views"
    assert details["viewsShort"] == "1.2M"
    assert details["date"] == "Oct 25, 2009"
    assert details["likes"] == "18M"
    assert details["channel"] == {
        "id": yt.CHANNEL,
        "name": "Rick Astley",
        "avatar": yt.AVATAR,
        "subscribers": "4.5M subscribers",
        "verified": True,
    }
    assert details["playable"] is True
    assert details["commentsToken"] == "comments-1"
    assert details["relatedNext"] == "related-2"
    assert len(details["related"]) == 2


def test_description_links_are_unwrapped_and_typed() -> None:
    text = pages.rich_text(yt.description())

    assert text is not None
    assert text["links"] == [
        {"start": 10, "length": 11, "url": "https://example.org/"},
        {"start": 22, "length": 4, "video": yt.VIDEO, "seconds": 65},
        {"start": 33, "length": 6, "search": "#music"},
    ]


def test_unplayable_videos_say_why() -> None:
    player = {**yt.player(), "playabilityStatus": {"status": "LOGIN_REQUIRED", "reason": "Sign in"}}

    details = pages.watch(yt.watch_page(), player)

    assert details["playable"] is False
    assert details["reason"] == "Sign in"


def test_comments_with_count_sort_options_replies_and_next_page() -> None:
    page: Any = pages.comments(yt.comments_response())

    assert page["count"] == "954"
    assert page["sort"] == [
        {"label": "Top", "token": "sort-top", "selected": True},
        {"label": "Newest", "token": "sort-new", "selected": False},
    ]
    assert page["next"] == "comments-2"
    first, second = page["comments"]
    assert first["id"] == "c1"
    assert first["text"] == {"text": "First!", "links": []}
    assert first["likes"] == "843"
    assert first["replies"] == 7
    assert first["repliesToken"] == "replies-c1"
    assert first["hearted"] is True
    assert first["author"]["name"] == "@someone"
    assert second["replies"] == 0
    assert second["repliesToken"] is None


def test_channel_page_header_and_videos() -> None:
    page: Any = pages.channel(yt.channel_page())

    assert page["id"] == yt.CHANNEL
    assert page["name"] == "Rick Astley"
    assert page["handle"] == "@RickAstleyYT"
    assert page["subscribers"] == "4.5M subscribers"
    assert page["videoCount"] == "300 videos"
    assert page["avatar"] == "https://yt3.googleusercontent.com/a=s176-c-k-no-rj"
    assert page["banner"] == "https://yt3.googleusercontent.com/b=w2560"
    assert [video["id"] for video in page["videos"]] == [yt.VIDEO, yt.OTHER]
    assert "channel" not in page["videos"][0]
    assert page["next"] == "channel-2"


@pytest.mark.parametrize(
    ("text", "seconds"),
    [
        ("7h ago", 7 * 3600),
        ("1mo ago", 30 * 86400),
        ("2 weeks ago", 14 * 86400),
        ("Streamed 3 days ago", 3 * 86400),
        ("5 minutes ago", 300),
        ("1 year ago", 365 * 86400),
        ("Oct 25, 2009", None),
        (None, None),
    ],
)
def test_relative_dates(text: str | None, seconds: int | None) -> None:
    assert pages.ago_seconds(text) == seconds


def test_durations() -> None:
    assert pages.duration_seconds("1:02:03") == 3723
    assert pages.duration_seconds("3:33") == 213
    assert pages.duration_seconds("LIVE") is None


def test_suggestions_from_the_jsonp_answer() -> None:
    body = 'window.google.ac.h(["rick",[["rick astley",0,[512]],["rick roll",0]],{"k":1}])'

    assert pages.suggestions(body) == ["rick astley", "rick roll"]
    assert pages.suggestions("nonsense") == []


def test_image_urls_are_rewritten_everywhere() -> None:
    value: Any = {
        "thumbnail": "a",
        "channel": {"avatar": "b", "name": "c"},
        "list": [{"banner": "d"}],
    }

    rewritten = pages.rewrite_images(value, lambda url: f"proxy:{url}")

    assert rewritten == {
        "thumbnail": "proxy:a",
        "channel": {"avatar": "proxy:b", "name": "c"},
        "list": [{"banner": "proxy:d"}],
    }


def test_page_data_is_read_from_the_html() -> None:
    page, version = parse_page(yt.html(yt.watch_page(), yt.player()))

    assert version == "2.20991231.00.00"
    assert pages.get(page.player, "videoDetails", "videoId") == yt.VIDEO
    assert "contents" in page.initial_data


def test_a_page_without_data_is_an_error() -> None:
    with pytest.raises(YouTubeError):
        parse_page("<html>Before you continue to YouTube</html>")
