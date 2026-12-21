# Writing an application

An application connector is a small web application: an HTTP API in Python
plus a UI in `ui/`. Sediment runs the Python side in a gVisor sandbox with the
network exit the user chose, serves the UI, and forwards the UI's API calls.

```
browser ── /apps/<id>/            ──► Sediment serves ui/ (static files)
        ── /apps/<id>/api/...     ──► Sediment ──unix socket──► your handle()
        ── /api/sources/<id>/...  ──► Sediment reads your saved items (offline too)
```

## The contract

Subclass `ApplicationConnector` and implement:

| Method | Purpose |
| --- | --- |
| `accepts(url)` | whether a URL is an item the app can save (pure, no network) |
| `save_item(url, archive)` | save one item into `archive`, then commit |
| `handle(request, context)` | answer the UI: `request.path` starts with `/api/` |

`handle` receives a `Request` (method, path, query, lower-case headers, body)
and returns a `Response`. Bodies are bytes, or an iterable of chunks streamed
to the browser (set `Content-Length` when known). `Response.json(...)` and
`Response.error(status, message)` cover most cases. A `Router` maps
`(method, "/api/things/{id}")` patterns to handlers; see the template or
`connectors/applications/youtube/src/sediment_connector_youtube/connector.py`.

`handle` is called from several threads at once: protect shared state with a
lock. An exception becomes a 500 answer; the app keeps running.

## The context

`AppContext` gives:

- `context.data_dir`: the app's private directory (`/data` in the sandbox),
  for its own files such as a user database (history, subscriptions). It is
  personal: it never goes into a `.sediment` file.
- `context.save_job()`: an archive for one save job:

  ```python
  with context.save_job() as archive:
      self.save_item(url, archive)   # puts, then archive.commit()
  ```

  When the block exits, the job is handed to Sediment, which ingests it into
  the app's `.sediment` file. If the block raises, the job is discarded. See
  "Outbox" in [archive.md](archive.md).

## The sandbox

Inside Sediment, the app runs as
`python -m sediment_connector.serve /app/manifest.toml`, in a gVisor sandbox:

- Read-only: the connector folder, its dependencies, the Python runtime with
  deno and ffmpeg (on `PATH`).
- Writable: `/data`, `/staging`, `/tmp`.
- Network: through the exit the user chose (local, VPN or proxy), and only
  for this app.
- Dependencies listed in the manifest's `[application] auto_update` are
  upgraded by Sediment at start and daily (see [manifest.md](manifest.md)).

## The UI

Plain HTML, CSS and JavaScript modules in `ui/`, no build step. Use relative
URLs for the app's API (`fetch('api/search?q=...')`): the UI is served under
`/apps/<id>/`. Read saved items from Sediment:

| Endpoint | Returns |
| --- | --- |
| `GET /api/sources/<id>/entries?prefix=...` | `{"entries": [{key, size, mime, class, stored_at, metadata}]}` |
| `GET /api/sources/<id>/content?key=...` | the content, with range requests |

`<id>` is the first path segment after `/apps/` in `location.pathname`.

Privacy rules for the UI: the browser must never contact the source site
directly (proxy images and media through the API, as the YouTube app does),
and text from the site must never be inserted with `innerHTML`.

## Developing

`just app-dev <id>` runs the app on http://127.0.0.1:8765/ with its UI, using
your network and `.dev/<id>/` for data and staging. Sediment's library is not
available there.
