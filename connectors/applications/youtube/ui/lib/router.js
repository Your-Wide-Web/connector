// Routes live in the URL hash, shaped like YouTube's paths:
// `#/`, `#/results?search_query=`, `#/watch?v=`, `#/channel/<id>`, `#/feed/<name>`.

/** The current route: `{path, params}`. */
export function currentRoute() {
  const hash = location.hash.slice(1) || '/';
  const [path, query = ''] = hash.split('?');
  // Routes of earlier versions of this app.
  const legacyWatch = /^\/watch\/([A-Za-z0-9_-]{11})$/.exec(path);
  if (legacyWatch) {
    return { path: '/watch', params: new URLSearchParams({ v: legacyWatch[1] }) };
  }
  if (path === '/search') {
    const q = new URLSearchParams(query).get('q') ?? '';
    return { path: '/results', params: new URLSearchParams({ search_query: q }) };
  }
  return { path, params: new URLSearchParams(query) };
}

/** Go to a route, such as `/watch?v=...`. */
export function navigate(path) {
  location.hash = `#${path}`;
}
