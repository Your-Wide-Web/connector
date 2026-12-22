// The home page: chips on top, then a grid of videos (the feed built on the box).

import { ApiError, app } from '../lib/api.js';
import { emptyState, gridCard, skeletonGrid } from '../lib/components.js';
import { h, show } from '../lib/dom.js';
import { icon } from '../lib/icons.js';

/** How many cards are added at a time as the page scrolls. */
const PAGE_SIZE = 24;

export async function renderHome(view, params, signal) {
  const chip = params.get('chip') ?? 'all';
  show(view, h('div', { class: 'chips-bar' }), skeletonGrid());
  let feed;
  try {
    feed = await app.feed(chip, signal);
  } catch (error) {
    if (error.name === 'AbortError') {
      return;
    }
    const unreachable = !(error instanceof ApiError) || error.status === 0 || error.status >= 500;
    show(
      view,
      unreachable
        ? emptyState(
            'download',
            'YouTube can’t be reached right now',
            'Your downloads still play without the internet.',
            h('a', { class: 'pill-button', href: '#/feed/downloads' }, 'Go to Downloads'),
          )
        : emptyState('notInterested', 'Something went wrong', error.message),
    );
    return;
  }
  if (feed.empty) {
    show(
      view,
      emptyState(
        'search',
        'Try searching to get started',
        'Start watching videos to build a feed of videos you’ll love. Your feed is made on this box, from what you watch, like and subscribe to.',
      ),
    );
    return;
  }
  const grid = h('div', { class: 'video-grid' });
  const sentinel = h('div', { class: 'sentinel' });
  let shown = 0;
  const more = () => {
    const next = feed.items.slice(shown, shown + PAGE_SIZE);
    grid.append(...next.map((video) => gridCard(video)));
    shown += next.length;
    sentinel.hidden = shown >= feed.items.length;
  };
  more();
  const observer = new IntersectionObserver((entries) => {
    if (entries.some((entry) => entry.isIntersecting)) {
      more();
    }
  }, { rootMargin: '1200px' });
  observer.observe(sentinel);
  signal.addEventListener('abort', () => observer.disconnect());
  show(
    view,
    chipsBar(feed.chips),
    feed.items.length ? grid : emptyState('history', 'Nothing here yet', 'Watch more videos to fill this list.'),
    sentinel,
  );
}

/** The row of chips, scrollable with arrows like YouTube's. */
function chipsBar(chips) {
  const row = h(
    'div',
    { class: 'chips', role: 'tablist' },
    chips.map((chip) =>
      h(
        'a',
        {
          class: `chip${chip.selected ? ' selected' : ''}`,
          role: 'tab',
          'aria-selected': String(chip.selected),
          href: chip.id === 'all' ? '#/' : `#/?chip=${encodeURIComponent(chip.id)}`,
        },
        chip.label,
      ),
    ),
  );
  const left = h('button', { type: 'button', class: 'icon-button chips-arrow left', 'aria-label': 'Previous', hidden: true }, icon('chevronLeft'));
  const right = h('button', { type: 'button', class: 'icon-button chips-arrow right', 'aria-label': 'Next', hidden: true }, icon('chevronRight'));
  const update = () => {
    left.hidden = row.scrollLeft <= 0;
    right.hidden = row.scrollLeft + row.clientWidth >= row.scrollWidth - 1;
  };
  left.addEventListener('click', () => row.scrollBy({ left: -row.clientWidth * 0.7, behavior: 'smooth' }));
  right.addEventListener('click', () => row.scrollBy({ left: row.clientWidth * 0.7, behavior: 'smooth' }));
  row.addEventListener('scroll', update, { passive: true });
  requestAnimationFrame(update);
  return h('div', { class: 'chips-bar' }, left, row, right);
}
