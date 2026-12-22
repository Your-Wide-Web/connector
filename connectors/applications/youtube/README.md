# YouTube

Search, watch and save YouTube videos, then watch the saved ones offline. This
is the reference **application** connector.

## What is saved

One saved video produces up to three archive entries:

| Key | Content | MIME | Storage class |
| --- | --- | --- | --- |
| `https://www.youtube.com/watch?v=<id>` | the video file | `video/mp4`, `video/webm`... | `raw-seekable` |
| `https://www.youtube.com/watch?v=<id>#info.json` | public metadata, JSON | `application/json` | `text` |
| `https://www.youtube.com/watch?v=<id>#thumbnail` | the thumbnail, if any | `image/webp`, `image/jpeg`... | `media` |

The video entry's metadata links the two others (`info`, `thumbnail`). Every
entry's timestamp is the video's publication time.

Accepted URLs: `youtube.com/watch?v=`, `youtu.be/`, `/shorts/`, `/embed/`,
`/live/`, on `www.`, `m.` and `music.` hosts. Every URL is reduced to the
canonical `https://www.youtube.com/watch?v=<id>`, which drops tracking
parameters such as `si=`.

## What the app does

YouTube's interface (home, search, watch page, channels, history), private:

- **Home** is a feed built on the box, since YouTube has none for signed-out
  users: the latest uploads of your subscriptions and the videos YouTube
  suggests next to what you watched and liked, with chips to filter them.
- **Search** with suggestions, **channel pages**, and the **watch page** with
  likes, description (links and timestamps), comments with replies and sorting,
  and suggestions on the side.
- **Player**: YouTube's controls and keyboard shortcuts, quality from 144p to
  4K (DASH: separate video and audio streams played with MediaSource), speed,
  captions, audio tracks of dubbed videos, theater mode, autoplay of the next
  video. Browsers without MediaSource get the 360p single-file stream.
- **Subscribe, like, dislike, history** are local: they live in the app's
  database on the box and shape the home feed; nothing is sent to YouTube.
- **Download** saves a video for offline viewing: up to 1080p H.264 + AAC
  merged into MP4 by ffmpeg (or the best single file without ffmpeg), with the
  thumbnail and the public metadata, into Sediment's library.
- **Watch downloaded videos** from Sediment's library, also when the app or the
  network is down.

## How it works

| Module | Role |
| --- | --- |
| `connector.py` | `YouTubeConnector`: API routes (`handle`) and saving |
| `web.py` | YouTube's website as a signed-out browser: pages and the innertube API |
| `pages.py` | parsers of YouTube's page data: cards, watch page, comments, channels |
| `feed.py` | the home feed built on the box |
| `library.py` | the user database (SQLite in the app's data directory) |
| `extractor.py` | everything through yt-dlp: streams, captions, details fallback, downloads |
| `upstream.py` | proxying streams and images, so the browser never contacts Google |
| `cache.py` | a small time-limited cache for parsed pages and resolved streams |
| `jobs.py` | background save queue (one download at a time) |
| `metadata.py` | the allowlist of public fields |
| `ids.py` | video ids, canonical URLs and archive keys |
| `ui/` | the app's interface (see `ui/README.md`) |

What YouTube shows around a video (suggestions, comments, channel pages,
search results) comes from the data embedded in its pages (`ytInitialData`)
and from the JSON API its pages call. YouTube changes these often, so the
parsers are lenient: missing parts are left out rather than failing, and video
cards are found wherever they are in a page. If a watch page cannot be read,
the details come from yt-dlp instead. Requests are made in English, signed out,
with no cookie but the one declining the consent banner.

Streams and captions come from [yt-dlp](https://github.com/yt-dlp/yt-dlp),
used through its Python API. YouTube requires solving JavaScript challenges:
yt-dlp does it with `yt-dlp-ejs`, run by deno, which Sediment provides in the
app's sandbox. The manifest lists `yt-dlp` and `yt-dlp-ejs` in `auto_update`:
Sediment keeps them at their latest version on the box, and a daily workflow
upgrades them in this repository. yt-dlp is reached only through the small
`YoutubeDL` protocol and the network through a `Fetcher`, so tests substitute
fakes and never touch the network. The yt-dlp cache is disabled.

## Privacy

yt-dlp's info dict contains data that must not reach a shareable `.sediment`
file or the browser: signed media URLs that embed the requester's IP address,
HTTP headers, cookies. Metadata is therefore built from an **allowlist**
(`PUBLIC_FIELDS`), both for saving and for the API. No cookies or credentials
are ever passed to yt-dlp. The app logs no request paths (they contain search
queries). Stream URLs never reach the browser: it gets the app's URLs, and
images are fetched through the app, which only fetches YouTube's image hosts.
User data (history, likes, dislikes, subscriptions) lives in the app's own
database (`/data/library.sqlite3`), never in the `.sediment` file, and is
never sent to YouTube.

## Limitations

- The home feed needs a little history (or subscriptions) to have something to
  show; YouTube's own recommendations need an account.
- Comments and likes are read-only: posting needs an account.
- Playlists, Shorts and live chat are not shown; playlists and channels are
  not saved as a whole (`noplaylist`).
- Subtitles are not saved with downloads yet.
