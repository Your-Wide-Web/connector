// Building blocks shared by the views: video cards, avatars, menus, toasts.

import { app } from './api.js';
import { h } from './dom.js';
import { duration } from './format.js';
import { icon } from './icons.js';
import { save, store } from './store.js';

export const watchHref = (id, seconds) => `#/watch?v=${id}${seconds ? `&t=${Math.floor(seconds)}` : ''}`;
export const channelHref = (id) => `#/channel/${id}`;

/** A channel avatar (a coloured initial when there is no image). */
export function avatar(channel, size = 36) {
  const name = channel?.name ?? '';
  if (channel?.avatar) {
    return h('img', {
      class: 'avatar',
      src: channel.avatar,
      alt: '',
      width: size,
      height: size,
      // Small: load them first, before the thumbnails, so cards never look empty.
      fetchpriority: 'high',
      style: `--size:${size}px`,
    });
  }
  const hue = [...name].reduce((sum, char) => sum + char.charCodeAt(0), 0) % 360;
  return h(
    'span',
    { class: 'avatar avatar-letter', style: `--size:${size}px;--hue:${hue}`, 'aria-hidden': 'true' },
    (name.replace(/^@/, '')[0] ?? '?').toUpperCase(),
  );
}

/** A channel name with its verified badge. */
export function channelName(channel, { link = true } = {}) {
  if (!channel?.name) {
    return null;
  }
  const content = [channel.name, channel.verified && icon('verified', 'icon verified')];
  return link && channel.id
    ? h('a', { class: 'channel-name', href: channelHref(channel.id), title: channel.name }, content)
    : h('span', { class: 'channel-name', title: channel.name }, content);
}

/** The thumbnail of a video with its duration, badges and watch progress. */
export function thumbnail(video, { href = watchHref(video.id) } = {}) {
  const seconds = video.duration ?? null;
  const text = video.durationText ?? duration(seconds);
  const progress =
    video.position && seconds ? Math.min(1, video.position / seconds) : video.position ? 1 : 0;
  return h(
    'a',
    { class: 'thumbnail', href, tabindex: '-1', 'aria-hidden': 'true' },
    h('img', { src: video.thumbnail ?? app.thumbnailUrl(video.id), alt: '', loading: 'lazy' }),
    video.live
      ? h('span', { class: 'time-badge live' }, 'LIVE')
      : text && h('span', { class: 'time-badge' }, text),
    progress > 0 && h('span', { class: 'watched', style: `--progress:${progress * 100}%` }),
  );
}

/** `▷ 2.4M  7h ago`, the metadata line of a card. */
function stats(video) {
  const parts = [];
  if (video.views) {
    parts.push(
      h('span', { class: 'views' }, video.live ? null : icon('play', 'icon views-icon'), video.views),
    );
  }
  if (video.published) {
    parts.push(h('span', {}, video.published));
  }
  if (store.savedVideo(video.id)) {
    parts.push(h('span', { class: 'saved-mark' }, icon('downloaded', 'icon'), 'Downloaded'));
  }
  return parts.length ? h('div', { class: 'card-stats' }, parts) : null;
}

function badges(video) {
  const list = video.badges ?? [];
  return list.length ? h('div', { class: 'badges' }, list.map((b) => h('span', { class: 'badge' }, b))) : null;
}

/** The menu of a card (⋮): save for offline, open the channel. */
function cardMenu(video, extra = []) {
  const items = [
    {
      icon: store.savedVideo(video.id) ? 'downloaded' : 'download',
      label: store.savedVideo(video.id) ? 'Downloaded' : 'Download',
      disabled: Boolean(store.savedVideo(video.id) || store.job(video.id)),
      action: () => save(video.id, video).then(() => toast('Downloading…')),
    },
    {
      icon: 'link',
      label: 'Copy link',
      action: () => copyLink(`https://www.youtube.com/watch?v=${video.id}`),
    },
    ...extra,
  ];
  return menuButton(items, 'Action menu');
}

/** A video in a grid (home, channel). */
export function gridCard(video, { showChannel = true, menuItems = [] } = {}) {
  return h(
    'div',
    { class: 'grid-card', 'data-video': video.id },
    thumbnail(video),
    h(
      'div',
      { class: 'card-details' },
      showChannel &&
        video.channel &&
        (video.channel.id
          ? h('a', { class: 'card-avatar', href: channelHref(video.channel.id), tabindex: '-1' }, avatar(video.channel))
          : h('span', { class: 'card-avatar' }, avatar(video.channel))),
      h(
        'div',
        { class: 'card-text' },
        h('h3', { class: 'card-title' }, h('a', { href: watchHref(video.id), title: video.title }, video.title)),
        showChannel && h('div', { class: 'card-channel' }, channelName(video.channel)),
        stats(video),
        badges(video),
      ),
      cardMenu(video, menuItems),
    ),
  );
}

/** A video in a list (search results, history): big thumbnail, details on the right. */
export function listCard(video, { menuItems = [] } = {}) {
  return h(
    'div',
    { class: 'list-card', 'data-video': video.id },
    thumbnail(video),
    h(
      'div',
      { class: 'card-text' },
      h('h3', { class: 'card-title' }, h('a', { href: watchHref(video.id), title: video.title }, video.title)),
      stats(video),
      video.channel &&
        h(
          'div',
          { class: 'card-channel' },
          video.channel.id
            ? h('a', { href: channelHref(video.channel.id), tabindex: '-1' }, avatar(video.channel, 24))
            : avatar(video.channel, 24),
          channelName(video.channel),
        ),
      video.snippet && h('p', { class: 'card-snippet' }, video.snippet),
      badges(video),
    ),
    cardMenu(video, menuItems),
  );
}

/** A video next to the player: small thumbnail, details on the right. */
export function compactCard(video) {
  return h(
    'div',
    { class: 'compact-card', 'data-video': video.id },
    thumbnail(video),
    h(
      'div',
      { class: 'card-text' },
      h('h3', { class: 'card-title' }, h('a', { href: watchHref(video.id), title: video.title }, video.title)),
      h('div', { class: 'card-channel' }, channelName(video.channel, { link: false })),
      stats(video),
      badges(video),
    ),
    cardMenu(video),
  );
}

// -- Menus -------------------------------------------------------------------------

let openMenu = null;

export function closeMenu() {
  openMenu?.remove();
  openMenu = null;
}

document.addEventListener('click', (event) => {
  if (openMenu && !openMenu.contains(event.target)) {
    closeMenu();
  }
});
document.addEventListener('keydown', (event) => {
  if (event.key === 'Escape') {
    closeMenu();
  }
});
window.addEventListener('hashchange', closeMenu);

/** A popup menu of `items` (`{icon, label, action, disabled, checked}`) next to `anchor`. */
export function showMenu(anchor, items) {
  closeMenu();
  const menu = h(
    'div',
    { class: 'popup-menu', role: 'menu' },
    items.map((item) =>
      h(
        'button',
        {
          type: 'button',
          role: 'menuitem',
          class: 'menu-item',
          disabled: item.disabled,
          onclick: (event) => {
            event.stopPropagation();
            closeMenu();
            item.action();
          },
        },
        item.icon ? icon(item.icon) : h('span', { class: 'icon' }),
        h('span', {}, item.label),
        item.checked && icon('check', 'icon menu-check'),
      ),
    ),
  );
  document.body.append(menu);
  const box = anchor.getBoundingClientRect();
  const width = menu.offsetWidth;
  const height = menu.offsetHeight;
  const left = Math.min(Math.max(8, box.right - width), innerWidth - width - 8);
  const below = box.bottom + 4 + height < innerHeight;
  menu.style.left = `${left + scrollX}px`;
  menu.style.top = `${(below ? box.bottom + 4 : Math.max(8, box.top - height - 4)) + scrollY}px`;
  openMenu = menu;
  menu.querySelector('button:not([disabled])')?.focus();
}

/** A ⋮ button opening a menu. */
export function menuButton(items, label) {
  const button = h(
    'button',
    { type: 'button', class: 'icon-button card-menu', 'aria-label': label, 'aria-haspopup': 'menu' },
    icon('more'),
  );
  button.addEventListener('click', (event) => {
    event.preventDefault();
    event.stopPropagation();
    showMenu(button, typeof items === 'function' ? items() : items);
  });
  return button;
}

// -- Toasts and small helpers -----------------------------------------------------------

let toastTimer = null;

/** A short message at the bottom left, like YouTube's. */
export function toast(message) {
  let element = document.getElementById('toast');
  if (!element) {
    element = h('div', { id: 'toast', class: 'toast', role: 'status' });
    document.body.append(element);
  }
  element.textContent = message;
  element.classList.add('shown');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => element.classList.remove('shown'), 3000);
}

export async function copyLink(url) {
  try {
    await navigator.clipboard.writeText(url);
    toast('Link copied to clipboard');
  } catch {
    toast(url);
  }
}

/** A message in place of content: icon, title, text. */
export function emptyState(iconName, title, text, ...actions) {
  return h(
    'div',
    { class: 'empty-state' },
    icon(iconName, 'icon empty-icon'),
    h('h2', {}, title),
    text && h('p', {}, text),
    actions,
  );
}

/** Calls `load()` when `sentinel` scrolls into view, until it returns false. */
export function infiniteScroll(sentinel, load) {
  let loading = false;
  const observer = new IntersectionObserver(
    async (entries) => {
      if (!entries.some((entry) => entry.isIntersecting) || loading) {
        return;
      }
      loading = true;
      try {
        if ((await load()) === false) {
          observer.disconnect();
          sentinel.remove();
        }
      } finally {
        loading = false;
      }
    },
    { rootMargin: '800px' },
  );
  observer.observe(sentinel);
  return () => observer.disconnect();
}

/** Skeleton cards shown while loading. */
export function skeletonGrid(count = 12) {
  return h(
    'div',
    { class: 'video-grid' },
    Array.from({ length: count }, () =>
      h(
        'div',
        { class: 'grid-card skeleton' },
        h('div', { class: 'thumbnail' }),
        h('div', { class: 'card-details' }, h('span', { class: 'avatar' }), h('div', { class: 'card-text' }, h('div', { class: 'line' }), h('div', { class: 'line short' }))),
      ),
    ),
  );
}

// -- Prefetching -------------------------------------------------------------------------

/** How long the pointer rests on a video before its page is prepared. */
const PREFETCH_DETAILS_MS = 150;
/**
 * How long before its streams are resolved too: slower, costlier for the box,
 * and YouTube grows suspicious of many resolutions at once.
 */
const PREFETCH_MEDIA_MS = 700;
const prefetched = new Set();
/** Work that must not compete with prefetching (a video being opened). */
let busy = 0;
let mediaPrefetching = false;

/** Pause prefetching until `promise` settles. */
export function pausePrefetch(promise) {
  busy += 1;
  promise.finally(() => {
    busy -= 1;
  });
}

/**
 * Like YouTube, prepare a video while the pointer rests on it: the app
 * caches the answers, so the watch page opens and plays sooner.
 */
function prefetchOnHover() {
  let timers = [];
  document.addEventListener('pointerover', (event) => {
    const card = event.target.closest?.('[data-video]');
    if (!card || card.contains(event.relatedTarget)) {
      return;
    }
    const id = card.dataset.video;
    timers.forEach(clearTimeout);
    timers = [];
    if (store.savedVideo(id)) {
      return;
    }
    const warm = (key, url, delay, media = false) => {
      if (!prefetched.has(key)) {
        timers.push(
          setTimeout(() => {
            // One stream resolution at a time, and never while a video opens.
            if (busy > 0 || (media && mediaPrefetching)) {
              return;
            }
            prefetched.add(key);
            mediaPrefetching ||= media;
            fetch(url)
              .catch(() => prefetched.delete(key))
              .finally(() => {
                if (media) {
                  mediaPrefetching = false;
                }
              });
          }, delay),
        );
      }
    };
    warm(`v:${id}`, `api/videos/${id}`, PREFETCH_DETAILS_MS);
    warm(`m:${id}`, `api/videos/${id}/media`, PREFETCH_MEDIA_MS, true);
  });
  document.addEventListener('pointerout', (event) => {
    const card = event.target.closest?.('[data-video]');
    if (card && !card.contains(event.relatedTarget)) {
      timers.forEach(clearTimeout);
      timers = [];
    }
  });
}

prefetchOnHover();
