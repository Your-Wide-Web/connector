"""Small, made-up data shaped like what YouTube's website returns.

Only the fields the parsers read are present, plus some noise. The shapes
follow real pages (December 2026); the content is invented.
"""

import json

VIDEO = "dQw4w9WgXcQ"
OTHER = "9bZkp7q19f0"
THIRD = "jNQXAC9IVRw"
CHANNEL = "UCuAXFkgsw1L7xaCfnd5JJOw"
OTHER_CHANNEL = "UCrDkAvwZum-UTjHmzDI2iIw"

SUBSCRIBERS_LABEL = "4.5 million subscribers, 300 videos"
CLIENT_VERSION = "2.20991231.00.00"
THUMB = "https://i.ytimg.com/vi/{}/hq720.jpg?sqp=abc"
AVATAR = "https://yt3.ggpht.com/ytc/avatar=s68-c-k-c0x00ffffff-no-rj"


def lockup(
    video: str,
    title: str,
    *,
    channel: str | None = "Rick Astley",
    channel_id: str = CHANNEL,
    views: str = "1.2M",
    published: str = "3 days ago",
    duration: str = "3:33",
    badges: tuple[str, ...] = (),
) -> dict[str, object]:
    """A `lockupViewModel` as in suggestions and home feeds; without channel on channel pages."""
    rows: list[object] = []
    if channel is not None:
        rows.append(
            {
                "metadataParts": [
                    {
                        "text": {"content": channel},
                        "icon": {"name": "CHECK_CIRCLE_FILLED"},
                    }
                ]
            }
        )
    rows.append(
        {
            "metadataParts": [
                {
                    "text": {"content": views},
                    "accessibilityLabel": f"{views} views",
                    "leadingIcon": {"name": "PLAY_ARROW_OUTLINED"},
                },
                {"text": {"content": published}, "accessibilityLabel": published},
            ]
        }
    )
    metadata: dict[str, object] = {
        "title": {"content": title},
        "metadata": {"contentMetadataViewModel": {"metadataRows": rows}},
    }
    if channel is not None:
        metadata["image"] = {
            "decoratedAvatarViewModel": {
                "avatar": {
                    "avatarViewModel": {"image": {"sources": [{"url": AVATAR, "width": 68}]}}
                },
                "rendererContext": {
                    "commandContext": {
                        "onTap": {"innertubeCommand": {"browseEndpoint": {"browseId": channel_id}}}
                    }
                },
            }
        }
    return {
        "lockupViewModel": {
            "contentId": video,
            "contentType": "LOCKUP_CONTENT_TYPE_VIDEO",
            "contentImage": {
                "thumbnailViewModel": {
                    "image": {
                        "sources": [
                            {"url": THUMB.format(video) + "&small", "width": 168},
                            {"url": THUMB.format(video), "width": 336},
                        ]
                    },
                    "overlays": [
                        {
                            "thumbnailBottomOverlayViewModel": {
                                "badges": [{"thumbnailBadgeViewModel": {"text": duration}}]
                            }
                        },
                        {
                            "thumbnailOverlayBadgeViewModel": {
                                "thumbnailBadges": [
                                    {"thumbnailBadgeViewModel": {"text": badge}} for badge in badges
                                ]
                            }
                        },
                    ],
                }
            },
            "metadata": {"lockupMetadataViewModel": metadata},
        }
    }


def playlist_lockup() -> dict[str, object]:
    """A mix (playlist) in a list of videos: not a video card."""
    return {
        "lockupViewModel": {"contentId": "RDxyz", "contentType": "LOCKUP_CONTENT_TYPE_PLAYLIST"}
    }


def video_renderer(video: str, title: str) -> dict[str, object]:
    """A `videoRenderer`, as in search results."""
    return {
        "videoRenderer": {
            "videoId": video,
            "title": {"runs": [{"text": title}]},
            "thumbnail": {"thumbnails": [{"url": THUMB.format(video), "width": 720}]},
            "lengthText": {"simpleText": "1:02:03"},
            "shortViewCountText": {"simpleText": "889K views"},
            "publishedTimeText": {"simpleText": "8 hours ago"},
            "ownerText": {
                "runs": [
                    {
                        "text": "Some Channel",
                        "navigationEndpoint": {"browseEndpoint": {"browseId": OTHER_CHANNEL}},
                    }
                ]
            },
            "ownerBadges": [{"metadataBadgeRenderer": {"style": "BADGE_STYLE_TYPE_VERIFIED"}}],
            "channelThumbnailSupportedRenderers": {
                "channelThumbnailWithLinkRenderer": {
                    "thumbnail": {"thumbnails": [{"url": AVATAR, "width": 68}]}
                }
            },
            "detailedMetadataSnippets": [{"snippetText": {"runs": [{"text": "A snippet."}]}}],
            "badges": [
                {"metadataBadgeRenderer": {"label": "4K", "style": "BADGE_STYLE_TYPE_SIMPLE"}}
            ],
        }
    }


def continuation(token: str) -> dict[str, object]:
    """The item at the end of a list that loads more."""
    return {
        "continuationItemRenderer": {
            "continuationEndpoint": {"continuationCommand": {"token": token}}
        }
    }


def shorts_shelf() -> dict[str, object]:
    """Shorts, which the app leaves out."""
    return {"reelShelfRenderer": {"items": [{"shortsLockupViewModel": {"entityId": THIRD}}]}}


def search_page() -> dict[str, object]:
    """`ytInitialData` of a search results page."""
    return {
        "contents": {
            "twoColumnSearchResultsRenderer": {
                "primaryContents": {
                    "sectionListRenderer": {
                        "contents": [
                            {
                                "itemSectionRenderer": {
                                    "contents": [
                                        video_renderer(VIDEO, "Never Gonna Give You Up"),
                                        shorts_shelf(),
                                        video_renderer(OTHER, "Gangnam Style"),
                                    ]
                                }
                            },
                            continuation("search-2"),
                        ]
                    }
                }
            }
        }
    }


def description() -> dict[str, object]:
    """An attributed description with a web link (through YouTube's redirect) and a timestamp."""
    text = "Lyrics at example.org\n1:05 Chorus\n#music"
    return {
        "content": text,
        "commandRuns": [
            {
                "startIndex": 10,
                "length": 11,
                "onTap": {
                    "innertubeCommand": {
                        "urlEndpoint": {
                            "url": "https://www.youtube.com/redirect?event=desc&q=https%3A%2F%2Fexample.org%2F"
                        }
                    }
                },
            },
            {
                "startIndex": 22,
                "length": 4,
                "onTap": {
                    "innertubeCommand": {
                        "watchEndpoint": {"videoId": VIDEO, "startTimeSeconds": 65}
                    }
                },
            },
            {
                "startIndex": 33,
                "length": 6,
                "onTap": {
                    "innertubeCommand": {
                        "commandMetadata": {"webCommandMetadata": {"url": "/hashtag/music"}},
                        "browseEndpoint": {"browseId": "FEhashtag"},
                    }
                },
            },
        ],
    }


def watch_page() -> dict[str, object]:
    """`ytInitialData` of a watch page."""
    return {
        "contents": {
            "twoColumnWatchNextResults": {
                "results": {
                    "results": {
                        "contents": [
                            {
                                "videoPrimaryInfoRenderer": {
                                    "title": {"runs": [{"text": "Never Gonna Give You Up"}]},
                                    "viewCount": {
                                        "videoViewCountRenderer": {
                                            "viewCount": {"simpleText": "1,234,567 views"},
                                            "extraShortViewCount": {"simpleText": "1.2M"},
                                        }
                                    },
                                    "dateText": {"simpleText": "Oct 25, 2009"},
                                    "relativeDateText": {"simpleText": "17 years ago"},
                                    "videoActions": {
                                        "menuRenderer": {
                                            "topLevelButtons": [
                                                {
                                                    "segmentedLikeDislikeButtonViewModel": {
                                                        "likeButtonViewModel": {
                                                            "likeButtonViewModel": {
                                                                "toggleButtonViewModel": {
                                                                    "toggleButtonViewModel": {
                                                                        "defaultButtonViewModel": {
                                                                            "buttonViewModel": {
                                                                                "title": "18M"
                                                                            }
                                                                        }
                                                                    }
                                                                }
                                                            }
                                                        }
                                                    }
                                                }
                                            ]
                                        }
                                    },
                                }
                            },
                            {
                                "videoSecondaryInfoRenderer": {
                                    "owner": {
                                        "videoOwnerRenderer": {
                                            "thumbnail": {
                                                "thumbnails": [{"url": AVATAR, "width": 88}]
                                            },
                                            "title": {"runs": [{"text": "Rick Astley"}]},
                                            "navigationEndpoint": {
                                                "browseEndpoint": {"browseId": CHANNEL}
                                            },
                                            "subscriberCountText": {
                                                "simpleText": "4.5M subscribers"
                                            },
                                            "badges": [
                                                {
                                                    "metadataBadgeRenderer": {
                                                        "style": "BADGE_STYLE_TYPE_VERIFIED_ARTIST"
                                                    }
                                                }
                                            ],
                                        }
                                    },
                                    "attributedDescription": description(),
                                }
                            },
                            {
                                "itemSectionRenderer": {
                                    "sectionIdentifier": "comment-item-section",
                                    "contents": [continuation("comments-1")],
                                }
                            },
                        ]
                    }
                },
                "secondaryResults": {
                    "secondaryResults": {
                        "results": [
                            {
                                "itemSectionRenderer": {
                                    "contents": [
                                        lockup(OTHER, "Gangnam Style", channel="officialpsy"),
                                        playlist_lockup(),
                                        lockup(THIRD, "Me at the zoo", channel="jawed"),
                                        continuation("related-2"),
                                    ]
                                }
                            }
                        ]
                    }
                },
            }
        }
    }


def player() -> dict[str, object]:
    """`ytInitialPlayerResponse` of a watch page."""
    return {
        "playabilityStatus": {"status": "OK"},
        "videoDetails": {
            "videoId": VIDEO,
            "title": "Never Gonna Give You Up",
            "lengthSeconds": "213",
            "channelId": CHANNEL,
            "author": "Rick Astley",
            "shortDescription": "Short.",
            "isLive": False,
        },
        "microformat": {"playerMicroformatRenderer": {"publishDate": "2009-10-24T23:57:33-07:00"}},
    }


def channel_page() -> dict[str, object]:
    """`ytInitialData` of a channel's Videos tab."""
    return {
        "metadata": {
            "channelMetadataRenderer": {
                "externalId": CHANNEL,
                "title": "Rick Astley",
                "description": "Official channel.\nMore.",
                "avatar": {
                    "thumbnails": [
                        {"url": "https://yt3.googleusercontent.com/a=s900-c-k-no-rj", "width": 900}
                    ]
                },
            }
        },
        "header": {
            "pageHeaderRenderer": {
                "content": {
                    "pageHeaderViewModel": {
                        "banner": {
                            "imageBannerViewModel": {
                                "image": {
                                    "sources": [
                                        {
                                            "url": "https://yt3.googleusercontent.com/b=w2560",
                                            "width": 2560,
                                        }
                                    ]
                                }
                            }
                        },
                        "metadata": {
                            "contentMetadataViewModel": {
                                "metadataRows": [
                                    {
                                        "metadataParts": [
                                            {"text": {"content": "@RickAstleyYT"}},
                                            {
                                                "text": {"content": "4.5M"},
                                                "accessibilityLabel": SUBSCRIBERS_LABEL,
                                            },
                                        ]
                                    }
                                ]
                            }
                        },
                    }
                }
            }
        },
        "contents": {
            "twoColumnBrowseResultsRenderer": {
                "tabs": [
                    {
                        "tabRenderer": {
                            "title": "Home",
                            "selected": False,
                            "content": {"x": lockup(THIRD, "Not this tab")},
                        }
                    },
                    {
                        "tabRenderer": {
                            "title": "Videos",
                            "selected": True,
                            "content": {
                                "richGridRenderer": {
                                    "contents": [
                                        {
                                            "richItemRenderer": {
                                                "content": lockup(
                                                    VIDEO,
                                                    "Never Gonna Give You Up",
                                                    channel=None,
                                                    published="2 days ago",
                                                )
                                            }
                                        },
                                        {
                                            "richItemRenderer": {
                                                "content": lockup(
                                                    OTHER,
                                                    "Together Forever",
                                                    channel=None,
                                                    published="2 months ago",
                                                )
                                            }
                                        },
                                        continuation("channel-2"),
                                    ]
                                }
                            },
                        }
                    },
                ]
            }
        },
    }


def comment_thread(comment_id: str, text: str, *, replies: int = 0) -> dict[str, object]:
    """A top-level comment in a list; its content is in `comment_entities`."""
    thread: dict[str, object] = {
        "commentViewModel": {
            "commentViewModel": {
                "commentKey": f"key-{comment_id}",
                "toolbarStateKey": f"state-{comment_id}",
            }
        }
    }
    if replies:
        thread["replies"] = {
            "commentRepliesRenderer": {"contents": [continuation(f"replies-{comment_id}")]}
        }
    return {"commentThreadRenderer": thread}


def comment_entities(
    comment_id: str, text: str, *, replies: int = 0, hearted: bool = False
) -> list[object]:
    """The entities holding a comment's content and toolbar state."""
    return [
        {
            "entityKey": f"key-{comment_id}",
            "payload": {
                "commentEntityPayload": {
                    "properties": {
                        "commentId": comment_id,
                        "content": {"content": text},
                        "publishedTime": "2 days ago",
                    },
                    "author": {
                        "channelId": OTHER_CHANNEL,
                        "displayName": "@someone",
                        "avatarThumbnailUrl": AVATAR,
                        "isVerified": False,
                        "isCreator": False,
                    },
                    "toolbar": {
                        "likeCountNotliked": "843",
                        "replyCount": str(replies) if replies else "",
                    },
                }
            },
        },
        {
            "entityKey": f"state-{comment_id}",
            "payload": {
                "engagementToolbarStateEntityPayload": {
                    "heartState": "TOOLBAR_HEART_STATE_HEARTED"
                    if hearted
                    else "TOOLBAR_HEART_STATE_UNHEARTED"
                }
            },
        },
    ]


def comments_response() -> dict[str, object]:
    """A `next` API answer with the first page of comments."""
    return {
        "onResponseReceivedEndpoints": [
            {
                "reloadContinuationItemsCommand": {
                    "slot": "RELOAD_CONTINUATION_SLOT_HEADER",
                    "continuationItems": [
                        {
                            "commentsHeaderRenderer": {
                                "countText": {"runs": [{"text": "954"}, {"text": " Comments"}]},
                                "sortMenu": {
                                    "sortFilterSubMenuRenderer": {
                                        "subMenuItems": [
                                            {
                                                "title": "Top",
                                                "selected": True,
                                                "serviceEndpoint": {
                                                    "continuationCommand": {"token": "sort-top"}
                                                },
                                            },
                                            {
                                                "title": "Newest",
                                                "selected": False,
                                                "serviceEndpoint": {
                                                    "continuationCommand": {"token": "sort-new"}
                                                },
                                            },
                                        ]
                                    }
                                },
                            }
                        }
                    ],
                }
            },
            {
                "reloadContinuationItemsCommand": {
                    "slot": "RELOAD_CONTINUATION_SLOT_BODY",
                    "continuationItems": [
                        comment_thread("c1", "First!", replies=7),
                        comment_thread("c2", "Second"),
                        continuation("comments-2"),
                    ],
                }
            },
        ],
        "frameworkUpdates": {
            "entityBatchUpdate": {
                "mutations": [
                    *comment_entities("c1", "First!", replies=7, hearted=True),
                    *comment_entities("c2", "Second"),
                ]
            }
        },
    }


def html(initial_data: object, player_response: object | None = None) -> str:
    """A page embedding `initial_data` (and a player response) like YouTube's."""
    parts = [
        "<!DOCTYPE html><html><head>",
        f'<script>ytcfg.set({{"INNERTUBE_CLIENT_VERSION": "{CLIENT_VERSION}"}});</script>',
        f"<script>var ytInitialData = {json.dumps(initial_data)};</script>",
    ]
    if player_response is not None:
        parts.append(
            f"<script>var ytInitialPlayerResponse = {json.dumps(player_response)};"
            "var meta = 1;</script>"
        )
    parts.append("</head><body></body></html>")
    return "".join(parts)
