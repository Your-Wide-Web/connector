// Calls to the app's own API (relative URLs, forwarded by Sediment to the
// connector) and to Sediment's library of saved items (works offline).

/** Id of this app in Sediment, from the page URL `/apps/<id>/`; null in dev mode. */
export const APP_ID = /^\/apps\/([^/]+)\//.exec(location.pathname)?.[1] ?? null;

const WATCH_PREFIX = 'https://www.youtube.com/watch?v=';

/** An error with a message fit for the UI. */
export class ApiError extends Error {}

async function json(url, options) {
  let response;
  try {
    response = await fetch(url, { headers: { Accept: 'application/json' }, ...options });
  } catch {
    throw new ApiError('The app is unreachable.');
  }
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    throw new ApiError(body?.error ?? `Error ${response.status}.`);
  }
  return body;
}

export const app = {
  health: () => json('api/health'),
  search: (query) => json(`api/search?q=${encodeURIComponent(query)}`),
  video: (id) => json(`api/videos/${id}`),
  save: (id) => json(`api/videos/${id}/save`, { method: 'POST' }),
  jobs: () => json('api/jobs'),
  streamUrl: (id) => `api/videos/${id}/stream`,
  thumbnailUrl: (id) => `api/videos/${id}/thumbnail`,
};

/** Key of a video in the library. */
export const videoKey = (id) => WATCH_PREFIX + id;

function contentUrl(key) {
  return `/api/sources/${APP_ID}/content?key=${encodeURIComponent(key)}`;
}

/**
 * Saved videos, newest first: `{id, title, channel, duration, videoUrl, thumbnailUrl}`.
 * Empty when not running inside Sediment.
 */
export async function savedVideos() {
  if (!APP_ID) {
    return [];
  }
  const body = await json(
    `/api/sources/${APP_ID}/entries?prefix=${encodeURIComponent(WATCH_PREFIX)}`,
  );
  return body.entries
    .filter((entry) => !entry.key.includes('#'))
    .map((entry) => {
      const meta = entry.metadata ?? {};
      return {
        id: entry.key.slice(WATCH_PREFIX.length),
        title: meta.title ?? entry.key,
        channel: meta.channel ?? null,
        duration: meta.duration ?? null,
        storedAt: entry.stored_at,
        videoUrl: contentUrl(entry.key),
        thumbnailUrl: meta.thumbnail ? contentUrl(meta.thumbnail) : null,
        infoKey: meta.info ?? null,
      };
    })
    .sort((a, b) => b.storedAt - a.storedAt);
}

/** Public details of a saved video, from its `#info.json` entry. */
export async function savedDetails(video) {
  if (!video.infoKey) {
    return { title: video.title, channel: video.channel };
  }
  const response = await fetch(contentUrl(video.infoKey));
  if (!response.ok) {
    return { title: video.title, channel: video.channel };
  }
  return response.json();
}
