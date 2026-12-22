"""The user database: history, likes, dislikes, subscriptions."""

from pathlib import Path
from typing import Any

import pytest

from sediment_connector_youtube.library import Library, clean_card

VIDEO = "dQw4w9WgXcQ"
OTHER = "9bZkp7q19f0"
CHANNEL = "UCuAXFkgsw1L7xaCfnd5JJOw"
THUMB = "https://i.ytimg.com/vi/dQw4w9WgXcQ/mqdefault.jpg"


def card(video: str = VIDEO, **extra: object) -> Any:
    return {"id": video, "title": f"Video {video}", "thumbnail": THUMB, "duration": 213, **extra}


@pytest.fixture
def library(tmp_path: Path) -> Library:
    return Library(tmp_path / "data")


def test_history_is_most_recent_first_with_positions(library: Library) -> None:
    library.record_watch(card(VIDEO), 10)
    library.record_watch(card(OTHER), 5)
    library.record_watch(card(VIDEO), 42.5)

    history = library.history()

    assert [entry["id"] for entry in history] == [VIDEO, OTHER]
    assert history[0]["position"] == 42.5
    assert library.positions([VIDEO, OTHER, "unknown0000"]) == {VIDEO: 42.5, OTHER: 5}


def test_history_can_be_forgotten_one_by_one_or_all(library: Library) -> None:
    library.record_watch(card(VIDEO), 1)
    library.record_watch(card(OTHER), 1)

    library.forget(VIDEO)
    assert [entry["id"] for entry in library.history()] == [OTHER]
    library.forget()
    assert library.history() == []


def test_the_database_survives_a_restart(tmp_path: Path) -> None:
    Library(tmp_path).record_watch(card(), 3)

    assert [entry["id"] for entry in Library(tmp_path).history()] == [VIDEO]


def test_cards_keep_only_stable_facts_and_youtube_images() -> None:
    cleaned = clean_card(
        {
            "id": VIDEO,
            "title": "T",
            "thumbnail": "api/images?url=https%3A%2F%2Fi.ytimg.com%2Fvi%2Fx%2Fhq720.jpg",
            "views": "1M",
            "position": 3,
            "channel": {"id": CHANNEL, "name": "C", "avatar": "https://evil.example/a.png", "x": 1},
        }
    )

    assert cleaned == {
        "id": VIDEO,
        "title": "T",
        "thumbnail": "https://i.ytimg.com/vi/x/hq720.jpg",
        "channel": {"id": CHANNEL, "name": "C", "avatar": None},
    }


def test_cards_without_a_usable_thumbnail_get_youtubes() -> None:
    cleaned = clean_card({"id": VIDEO, "thumbnail": "/api/sources/youtube/content?key=x"})

    assert cleaned["thumbnail"] == f"https://i.ytimg.com/vi/{VIDEO}/mqdefault.jpg"


def test_cards_need_a_video_id() -> None:
    with pytest.raises(ValueError):
        clean_card({"id": "../etc"})


def test_likes_and_dislikes_exclude_each_other(library: Library) -> None:
    library.like(card())
    assert library.is_liked(VIDEO)

    library.dislike(VIDEO)
    assert not library.is_liked(VIDEO)
    assert library.disliked() == {VIDEO}

    library.like(card())
    assert library.disliked() == set()
    assert [entry["id"] for entry in library.liked()] == [VIDEO]
    library.unlike(VIDEO)
    assert library.liked() == []


def test_subscriptions(library: Library) -> None:
    library.subscribe(CHANNEL, "Rick Astley", "https://yt3.ggpht.com/a")
    library.subscribe(CHANNEL, "Rick Astley", None)  # Keeps the avatar.

    assert library.subscriptions() == [
        {"id": CHANNEL, "name": "Rick Astley", "avatar": "https://yt3.ggpht.com/a"}
    ]
    assert library.is_subscribed(CHANNEL)
    library.unsubscribe(CHANNEL)
    assert library.subscriptions() == []
