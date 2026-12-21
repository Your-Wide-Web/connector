# __NAME__ application UI

The application's own user interface: plain HTML, CSS and JavaScript (no build
step). Sediment serves this folder at `/apps/<id>/` and forwards
`/apps/<id>/api/...` to the connector's `handle` method, so the UI calls its
API with relative URLs (`fetch('api/...')`). Saved items are read from
Sediment at `/api/sources/<id>/...`, which also works offline.

Develop with `just app-dev <id>`. See docs/applications.md.
