# YouTube

Save YouTube videos to watch them offline, with their thumbnail and public
metadata. This is the reference **application** connector.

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

## How it works

[yt-dlp](https://github.com/yt-dlp/yt-dlp) (its Python API, `yt_dlp.YoutubeDL`)
resolves the video and downloads it into a temporary directory, which is then
streamed into the archive and deleted. The format is `b`: the best single file
that already contains audio and video, so no ffmpeg merge is needed. The
yt-dlp cache is disabled.

The code is in `src/sediment_connector_youtube/connector.py`. yt-dlp is
reached only through the small `YoutubeDL` protocol, so tests substitute a
fake and never touch the network.

## Privacy

yt-dlp's info dict contains data that must not reach a shareable `.sediment`
file: signed media URLs that embed the requester's IP address, HTTP headers,
cookies. The metadata is therefore built from an **allowlist**
(`PUBLIC_FIELDS`): title, description, channel, dates, duration, tags,
chapters, dimensions and public counters. No cookies or credentials are ever
passed to yt-dlp. User data of the application (history, likes,
subscriptions) belongs to the app's own database, not to this connector.

## Limitations

- Single-file formats only: often lower than the best available resolution.
  Higher qualities need an ffmpeg merge (open question: will ffmpeg be in the
  application microVM?).
- Playlists and channels are not saved as a whole (`noplaylist`).
- Subtitles are not saved yet.
- `network.domains` is a best-effort list of the hosts yt-dlp contacts.
- No UI yet: see `ui/README.md`.
