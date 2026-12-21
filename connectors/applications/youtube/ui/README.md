# YouTube application UI

Plain HTML, CSS and JavaScript modules, no build step. Sediment serves this
folder at `/apps/youtube/`; the UI calls the connector's API with relative URLs
(`api/...`, see `connector.py`) and reads saved videos from Sediment
(`/api/sources/youtube/...`), which keeps working offline.

| File | Role |
| --- | --- |
| `index.html`, `app.css` | page shell and styles (light and dark) |
| `app.js` | routes (`#/`, `#/search?q=`, `#/watch/<id>`) and views |
| `lib/api.js` | calls to the app API and to Sediment's library |
| `lib/dom.js` | DOM helpers; text never goes through `innerHTML` |
| `lib/format.js` | durations and view counts |

The browser never contacts YouTube: thumbnails and streams are proxied by the
app, so they use the app's network exit. User data (history, subscriptions)
will live in the app's own database (`/data`), never in the `.sediment` file.

Develop with `just app-dev youtube` (uses the network), then open
http://127.0.0.1:8765/. The saved-videos library is only available inside
Sediment.
