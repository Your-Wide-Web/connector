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

- **Search** YouTube and **watch** videos live. The live stream is a single
  progressive MP4 (format 18, 360p), proxied by the app with range requests.
- **Save** videos for offline viewing: up to 1080p H.264 + AAC merged into MP4
  by ffmpeg (or the best single file without ffmpeg), with the thumbnail and
  the public metadata.
- **Watch saved videos** from Sediment's library, also when the app or the
  network is down.

## How it works

| Module | Role |
| --- | --- |
| `connector.py` | `YouTubeConnector`: API routes (`handle`) and saving |
| `extractor.py` | everything through yt-dlp: search, details, stream URL, download options |
| `upstream.py` | proxying streams and thumbnails, so the browser never contacts Google |
| `jobs.py` | background save queue (one download at a time) |
| `metadata.py` | the allowlist of public fields |
| `ids.py` | video ids, canonical URLs and archive keys |
| `ui/` | the app's interface (see `ui/README.md`) |

[yt-dlp](https://github.com/yt-dlp/yt-dlp) is used through its Python API.
YouTube requires solving JavaScript challenges: yt-dlp does it with
`yt-dlp-ejs`, run by deno, which Sediment provides in the app's sandbox. The
manifest lists `yt-dlp` and `yt-dlp-ejs` in `auto_update`: Sediment keeps them
at their latest version on the box, and a daily workflow upgrades them in this
repository. yt-dlp is reached only through the small `YoutubeDL` protocol and
the network through a `Fetcher`, so tests substitute fakes and never touch the
network. The yt-dlp cache is disabled.

## Privacy

yt-dlp's info dict contains data that must not reach a shareable `.sediment`
file or the browser: signed media URLs that embed the requester's IP address,
HTTP headers, cookies. Metadata is therefore built from an **allowlist**
(`PUBLIC_FIELDS`), both for saving and for the API. No cookies or credentials
are ever passed to yt-dlp. The app logs no request paths (they contain search
queries). User data (history, likes, subscriptions) will belong to the app's
own database, not to the `.sediment` file.

## Limitations

- Live playback is limited to 360p (the only progressive format); higher live
  qualities need a DASH player.
- Playlists and channels are not saved as a whole (`noplaylist`).
- Subtitles are not saved yet.
