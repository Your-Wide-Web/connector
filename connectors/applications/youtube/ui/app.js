// The YouTube app UI: YouTube's interface, served by Sediment at /apps/youtube/.
// Routes live in the URL hash (see lib/router.js); each view renders into
// <main> and stops its work (requests, player) when the route changes.

import { app } from './lib/api.js';
import { closeMenu } from './lib/components.js';
import { currentRoute } from './lib/router.js';
import { startStore } from './lib/store.js';
import { renderChannel } from './views/channel.js';
import { renderDownloads, renderHistory, renderLiked, renderSubscriptions, renderYou } from './views/feeds.js';
import { renderHome } from './views/home.js';
import { renderSearch } from './views/search.js';
import { layoutGuide, setSearchQuery, startShell } from './views/shell.js';
import { renderWatch } from './views/watch.js';

/** How often to retry the health check while the app is unreachable, in milliseconds. */
const HEALTH_RETRY_MS = 3000;

const view = document.getElementById('view');
const banner = document.getElementById('offline-banner');
let current = null;

startShell();
startStore();
addEventListener('hashchange', route);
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
  current?.abort();
  current = new AbortController();
  const { signal } = current;
  const { path, params } = currentRoute();
  closeMenu();
  layoutGuide();
  document.body.dataset.page = path.split('/')[1] || 'home';
  document.title = 'YouTube';
  if (path !== '/results') {
    setSearchQuery('');
  }
  if (path !== '/watch' || !document.querySelector('.watch')) {
    scrollTo(0, 0);
  }
  const channel = /^\/channel\/(UC[A-Za-z0-9_-]{22})$/.exec(path);
  const views = {
    '/': () => renderHome(view, params, signal),
    '/results': () => renderSearch(view, params, signal),
    '/watch': () => {
      scrollTo(0, 0);
      return renderWatch(view, params, signal);
    },
    '/feed/subscriptions': () => renderSubscriptions(view, signal),
    '/feed/history': () => renderHistory(view, signal),
    '/feed/liked': () => renderLiked(view, signal),
    '/feed/downloads': () => renderDownloads(view, signal),
    '/feed/you': () => renderYou(view, signal),
  };
  if (channel) {
    renderChannel(view, channel[1], signal);
  } else {
    (views[path] ?? views['/'])();
  }
}
