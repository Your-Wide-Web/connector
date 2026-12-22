# YouTube application UI

YouTube's interface in plain HTML, CSS and JavaScript modules, no build step.
Sediment serves this folder at `/apps/youtube/`; the UI calls the connector's
API with relative URLs (`api/...`, see `connector.py`) and reads downloaded
videos from Sediment (`/api/sources/youtube/...`), which keeps working offline.

| File | Role |
| --- | --- |
| `index.html`, `app.css` | page shell and styles (dark and light themes, responsive) |
| `app.js` | routes (YouTube's paths in the URL hash) and health check |
| `views/shell.js` | masthead (search with suggestions) and guide (side menu) |
| `views/home.js`, `search.js`, `watch.js`, `channel.js`, `feeds.js` | the pages |
| `player/player.js` | the player: controls, settings menu, shortcuts, autoplay |
| `player/dash.js` | adaptive streaming with MediaSource (segments, quality changes) |
| `player/mp4.js`, `player/webm.js` | segment indexes of MP4 (`sidx`) and WebM (Cues) streams |
| `lib/api.js` | calls to the app API and to Sediment's library |
| `lib/store.js` | shared state: downloads, download jobs, subscriptions |
| `lib/components.js` | video cards, avatars, menus, toasts |
| `lib/dom.js` | DOM helpers; text never goes through `innerHTML` |
| `lib/icons.js` | icons (Material Icons paths, Apache License 2.0) |
| `lib/format.js`, `lib/router.js` | formatting, routes |
| `fonts/` | Roboto (SIL Open Font License, see `fonts/LICENSE.md`) |

Routes: `#/` (home, `?chip=`), `#/results?search_query=`, `#/watch?v=&t=`,
`#/channel/<id>`, `#/feed/subscriptions`, `#/feed/history`, `#/feed/liked`,
`#/feed/downloads`, `#/feed/you`.

The browser never contacts YouTube: images and streams are proxied by the app,
so they use the app's network exit. Player settings (volume, captions,
theater mode, autoplay) and the theme are kept in the browser's local storage.

Develop with `just app-dev youtube` (uses the network), then open
http://127.0.0.1:8765/. Downloads are only available inside Sediment.
