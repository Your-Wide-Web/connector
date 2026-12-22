// Search results: a list of videos with big thumbnails, loading more as the page scrolls.

import { ApiError, app } from '../lib/api.js';
import { emptyState, infiniteScroll, listCard } from '../lib/components.js';
import { h, show } from '../lib/dom.js';
import { setSearchQuery } from './shell.js';

export async function renderSearch(view, params, signal) {
  const query = (params.get('search_query') ?? '').trim();
  setSearchQuery(query);
  if (!query) {
    show(view, emptyState('search', 'Search YouTube', 'Type what you are looking for in the search box.'));
    return;
  }
  const list = h('div', { class: 'results' });
  show(view, h('div', { class: 'results-page' }, h('p', { class: 'loading-line' }), list));
  let next;
  try {
    const page = await app.search(query, null, signal);
    next = page.next;
    if (!page.results.length) {
      show(view, emptyState('search', 'No results found', 'Try different keywords or remove search filters.'));
      return;
    }
    list.append(...page.results.map((video) => listCard(video)));
  } catch (error) {
    if (error.name === 'AbortError') {
      return;
    }
    show(view, emptyState('notInterested', 'Something went wrong', error instanceof ApiError ? error.message : null));
    return;
  }
  view.querySelector('.loading-line')?.remove();
  const sentinel = h('div', { class: 'sentinel spinner-row' }, h('span', { class: 'spinner' }));
  view.firstChild.append(sentinel);
  const seen = new Set([...list.children].map((card) => card.dataset.video));
  const stop = infiniteScroll(sentinel, async () => {
    if (!next) {
      return false;
    }
    try {
      const page = await app.search(query, next);
      next = page.next;
      list.append(
        ...page.results.filter((video) => !seen.has(video.id)).map((video) => {
          seen.add(video.id);
          return listCard(video);
        }),
      );
    } catch {
      return false;
    }
    return Boolean(next);
  });
  signal.addEventListener('abort', stop);
}
