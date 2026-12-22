// The YouTube app UI: home (saved videos), search results, and the watch page.
// Routes live in the URL hash: #/, #/search?q=..., #/watch/<id>.

import { ApiError, app, savedDetails, savedVideos } from './lib/api.js';
import { h, show } from './lib/dom.js';
import { duration, views } from './lib/format.js';

const view = document.getElementById('view');
const banner = document.getElementById('offline-banner');
const searchForm = document.getElementById('search-form');
const searchInput = document.getElementById('search-input');

/** Polling interval of save jobs, in milliseconds. */
const POLL_MS = 1000;
/** How long to wait for Sediment to ingest a finished save, in milliseconds. */
const INGEST_WAIT_MS = 60_000;
/** How often to retry the health check while the app is unreachable, in milliseconds. */
const HEALTH_RETRY_MS = 3000;

let stopPolling = () => {};

searchForm.addEventListener('submit', (event) => {
  event.preventDefault();
  const query = searchInput.value.trim();
  if (query) {
    location.hash = `#/search?q=${encodeURIComponent(query)}`;
  }
});

window.addEventListener('hashchange', route);
checkHealth();
route();

// The app may be unreachable for a moment (starting, restarting after an
// update): keep checking until it answers, so the banner does not stick.
async function checkHealth() {
  try {
    await app.health();
    banner.hidden = true;
  } catch {
    banner.hidden = false;
    setTimeout(checkHealth, HEALTH_RETRY_MS);
  }
}

function route() {
  stopPolling();
  const hash = location.hash.slice(1) || '/';
  const [path, query = ''] = hash.split('?');
  const watch = /^\/watch\/([A-Za-z0-9_-]{11})$/.exec(path);
  if (watch) {
    renderWatch(watch[1]);
  } else if (path === '/search') {
    const q = new URLSearchParams(query).get('q') ?? '';
    searchInput.value = q;
    renderSearch(q);
  } else {
    renderHome();
  }
}

async function loadSaved() {
  try {
    return await savedVideos();
  } catch {
    return [];
  }
}

function errorMessage(error) {
  return error instanceof ApiError ? error.message : 'Something went wrong.';
}

function card({ id, title, channel, duration: seconds, viewCount, thumbnailUrl, saved }) {
  const meta = [channel, views(viewCount)].filter(Boolean).join(' · ');
  return h(
    'a',
    { class: 'card', href: `#/watch/${id}` },
    h(
      'div',
      { class: 'thumb' },
      h('img', { src: thumbnailUrl ?? app.thumbnailUrl(id), alt: '', loading: 'lazy' }),
      saved && h('span', { class: 'badge saved' }, 'Saved'),
      duration(seconds) && h('span', { class: 'badge' }, duration(seconds)),
    ),
    h('p', { class: 'card-title' }, title),
    meta && h('p', { class: 'muted' }, meta),
  );
}

async function renderHome() {
  show(view, h('p', { class: 'muted' }, 'Loading…'));
  const saved = await loadSaved();
  const jobs = h('ul', { class: 'jobs' });
  show(
    view,
    h('section', { class: 'section', id: 'jobs-section', hidden: true }, h('h2', {}, 'Saving'), jobs),
    h(
      'section',
      { class: 'section' },
      h('h1', {}, 'Saved videos'),
      saved.length
        ? h('div', { class: 'grid' }, saved.map((video) => card({ ...video, saved: true })))
        : h('p', { class: 'muted' }, 'Search for a video and save it to watch it offline.'),
    ),
  );
  pollJobs((list) => {
    const active = list.filter((job) => job.state === 'queued' || job.state === 'running');
    document.getElementById('jobs-section').hidden = active.length === 0;
    show(
      jobs,
      active.map((job) =>
        h(
          'li',
          {},
          h('a', { href: `#/watch/${job.video}` }, job.video),
          ' ',
          h('progress', { max: 1, value: job.progress }),
        ),
      ),
    );
  });
}

async function renderSearch(query) {
  if (!query) {
    renderHome();
    return;
  }
  show(view, h('p', { class: 'muted' }, `Searching for “${query}”…`));
  try {
    const [{ results }, saved] = await Promise.all([app.search(query), loadSaved()]);
    const savedIds = new Set(saved.map((video) => video.id));
    show(
      view,
      h('h1', {}, `Results for “${query}”`),
      results.length
        ? h(
            'div',
            { class: 'grid' },
            results.map((result) =>
              card({ ...result, viewCount: result.view_count, saved: savedIds.has(result.id) }),
            ),
          )
        : h('p', { class: 'muted' }, 'No results.'),
    );
  } catch (error) {
    show(view, h('p', { role: 'alert' }, errorMessage(error)));
  }
}

async function renderWatch(id) {
  show(view, h('p', { class: 'muted' }, 'Loading…'));
  const saved = (await loadSaved()).find((video) => video.id === id);
  let details;
  try {
    details = saved ? await savedDetails(saved) : await app.video(id);
  } catch (error) {
    show(view, h('p', { role: 'alert' }, errorMessage(error)));
    return;
  }

  const status = h('span', { class: 'muted', id: 'save-status' });
  const saveButton = h(
    'button',
    { class: 'primary', type: 'button', disabled: Boolean(saved), onclick: () => save(id, saveButton, status) },
    saved ? 'Saved' : 'Save for offline',
  );
  const player = h('video', {
    controls: true,
    autoplay: true,
    preload: 'metadata',
    src: saved ? saved.videoUrl : app.streamUrl(id),
    'data-source': saved ? 'saved' : 'live',
  });
  const playError = playbackError(player);
  show(
    view,
    h(
      'article',
      { class: 'watch' },
      player,
      playError,
      h(
        'div',
        { class: 'watch-head' },
        h(
          'div',
          {},
          h('h1', {}, details.title ?? id),
          h('p', { class: 'muted' }, [details.channel, views(details.view_count)].filter(Boolean).join(' · ')),
        ),
        h('div', {}, saveButton, ' ', status),
      ),
      details.description && h('p', { class: 'description' }, details.description),
    ),
  );
  if (!saved) {
    followJob(id, saveButton, status);
  }
}

async function save(id, button, status) {
  button.disabled = true;
  try {
    await app.save(id);
    followJob(id, button, status);
  } catch (error) {
    button.disabled = false;
    status.textContent = errorMessage(error);
  }
}

/** Show the progress of the save job of `id`, if there is one, until it is in the library. */
function followJob(id, button, status) {
  pollJobs(async (list) => {
    const job = list.find((candidate) => candidate.video === id);
    if (!job) {
      return;
    }
    if (job.state === 'queued' || job.state === 'running') {
      button.disabled = true;
      status.textContent = `Saving… ${Math.round(job.progress * 100)}%`;
    } else if (job.state === 'failed') {
      button.disabled = false;
      status.textContent = `Saving failed: ${job.error}`;
      stopPolling();
    } else {
      stopPolling();
      status.textContent = 'Adding to your library…';
      if (await waitUntilSaved(id)) {
        button.textContent = 'Saved';
        status.textContent = '';
      } else {
        status.textContent = 'Saved, not in the library yet.';
      }
    }
  });
}

async function waitUntilSaved(id) {
  const deadline = Date.now() + INGEST_WAIT_MS;
  while (Date.now() < deadline) {
    if ((await loadSaved()).some((video) => video.id === id)) {
      return true;
    }
    await new Promise((resolve) => setTimeout(resolve, POLL_MS));
  }
  return false;
}

/** Call `onJobs(list)` now and every POLL_MS until the next route change. */
function pollJobs(onJobs) {
  let active = true;
  let timer = null;
  stopPolling = () => {
    active = false;
    clearTimeout(timer);
  };
  const tick = async () => {
    try {
      const { jobs } = await app.jobs();
      if (active) {
        await onJobs(jobs);
      }
    } catch {
      // The app may be down (offline mode): keep showing what we have.
    }
    if (active) {
      timer = setTimeout(tick, POLL_MS);
    }
  };
  tick();
}

/**
 * The message shown when `player` cannot play its source (upstream refused
 * the stream, the app was restarting…), with a button to try again.
 */
function playbackError(player) {
  const retry = h('button', { type: 'button' }, 'Retry');
  const notice = h(
    'p',
    { class: 'play-error', role: 'alert', hidden: true },
    'This video could not be played. ',
    retry,
  );
  player.addEventListener('error', () => {
    notice.hidden = false;
  });
  retry.addEventListener('click', () => {
    notice.hidden = true;
    player.load();
  });
  return notice;
}
