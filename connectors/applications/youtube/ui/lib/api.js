// Calls to the app's own API (relative URLs, forwarded by Sediment to the
// connector) and to Sediment's library of saved items (works offline).

/** Id of this app in Sediment, from the page URL `/apps/<id>/`; null in dev mode. */
export const APP_ID = /^\/apps\/([^/]+)\//.exec(location.pathname)?.[1] ?? null;

const WATCH_PREFIX = 'https://www.youtube.com/watch?v=';

/** An error with a message fit for the UI. */
export class ApiError extends Error {
  constructor(message, status = 0) {
    super(message);
    this.status = status;
  }
}

async function request(url, options = {}) {
  let response;
  try {
    response = await fetch(url, {
      ...options,
      headers: { Accept: 'application/json', ...(options.headers ?? {}) },
    });
  } catch (error) {
    if (error.name === 'AbortError') {
      throw error;
    }
    throw new ApiError('The app is unreachable.');
  }
  if (response.status === 204) {
    return null;
  }
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    throw new ApiError(body?.error ?? `Error ${response.status}.`, response.status);
  }
  return body;
}

const get = (url, signal) => request(url, { signal });
const send = (method, url, body) =>
  request(url, {
    method,
    headers: body === undefined ? {} : { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  });

function query(params) {
  const search = new URLSearchParams();
  for (const [name, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== '') {
      search.set(name, value);
    }
  }
  const text = search.toString();
  return text ? `?${text}` : '';
}

/** The fields of a card worth keeping in the user's library. */
export function cardOf(video) {
  return {
    id: video.id,
    title: video.title,
    thumbnail: video.thumbnail,
    duration: video.duration,
    durationText: video.durationText,
    channel: video.channel,
  };
}

export const app = {
  health: () => get('api/health'),
  feed: (chip, signal) => get(`api/feed${query({ chip })}`, signal),
  search: (q, continuation, signal) => get(`api/search${query({ q, continuation })}`, signal),
  suggestions: (q, signal) => get(`api/suggestions${query({ q })}`, signal),
  video: (id, signal) => get(`api/videos/${id}`, signal),
  related: (id, continuation) => get(`api/videos/${id}/related${query({ continuation })}`),
  media: (id, signal) => get(`api/videos/${id}/media`, signal),
  comments: (continuation) => get(`api/comments${query({ continuation })}`),
  channel: (id, continuation, signal) => get(`api/channels/${id}${query({ continuation })}`, signal),
  save: (id, video) => send('POST', `api/videos/${id}/save`, video ? { card: cardOf(video) } : undefined),
  jobs: () => get('api/jobs'),
  history: () => get('api/history'),
  recordWatch: (video, position) =>
    send('PUT', `api/history/${video.id}`, { card: cardOf(video), position }),
  forget: (id) => send('DELETE', id ? `api/history/${id}` : 'api/history'),
  liked: () => get('api/liked'),
  like: (video) => send('PUT', `api/liked/${video.id}`, cardOf(video)),
  unlike: (id) => send('DELETE', `api/liked/${id}`),
  dislike: (id) => send('PUT', `api/disliked/${id}`),
  undislike: (id) => send('DELETE', `api/disliked/${id}`),
  subscriptions: () => get('api/subscriptions'),
  subscriptionVideos: (signal) => get('api/subscriptions/videos', signal),
  subscribe: (channel) =>
    send('PUT', `api/subscriptions/${channel.id}`, { name: channel.name, avatar: channel.avatar }),
  unsubscribe: (id) => send('DELETE', `api/subscriptions/${id}`),
  streamUrl: (id) => `api/videos/${id}/stream`,
  formatUrl: (id, itag) => `api/videos/${id}/streams/${itag}`,
  captionUrl: (id, track) => `api/videos/${id}/captions/${track}.vtt`,
  thumbnailUrl: (id) => `api/videos/${id}/thumbnail`,
};

/** Key of a video in the library. */
export const videoKey = (id) => WATCH_PREFIX + id;

function contentUrl(key) {
  return `/api/sources/${APP_ID}/content?key=${encodeURIComponent(key)}`;
}

/**
 * Saved videos, newest first, as cards with `videoUrl` and `infoKey`.
 * Empty when not running inside Sediment.
 */
export async function savedVideos() {
  if (!APP_ID) {
    return [];
  }
  const body = await get(`/api/sources/${APP_ID}/entries?prefix=${encodeURIComponent(WATCH_PREFIX)}`);
  return body.entries
    .filter((entry) => !entry.key.includes('#'))
    .map((entry) => {
      const meta = entry.metadata ?? {};
      const id = entry.key.slice(WATCH_PREFIX.length);
      return {
        id,
        title: meta.title ?? entry.key,
        channel: meta.channel ? { name: meta.channel } : null,
        duration: meta.duration ?? null,
        storedAt: entry.stored_at,
        size: entry.size,
        videoUrl: contentUrl(entry.key),
        thumbnail: meta.thumbnail ? contentUrl(meta.thumbnail) : app.thumbnailUrl(id),
        infoKey: meta.info ?? null,
      };
    })
    .sort((a, b) => b.storedAt - a.storedAt);
}

/** Public metadata of a saved video, from its `#info.json` entry (yt-dlp's fields). */
export async function savedInfo(video) {
  if (!video.infoKey) {
    return null;
  }
  const response = await fetch(contentUrl(video.infoKey)).catch(() => null);
  return response?.ok ? response.json() : null;
}
