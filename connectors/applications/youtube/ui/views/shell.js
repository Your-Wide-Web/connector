// The parts around every page: the masthead (logo, search box) and the guide
// (the menu on the left), in its full, mini and drawer forms.

import { app } from '../lib/api.js';
import { avatar, channelHref, showMenu } from '../lib/components.js';
import { h, show } from '../lib/dom.js';
import { icon, logo } from '../lib/icons.js';
import { currentRoute, navigate } from '../lib/router.js';
import { onChange, store } from '../lib/store.js';

const THEME_KEY = 'youtube.theme';
const GUIDE_KEY = 'youtube.guide';
const SUGGEST_DELAY_MS = 150;

const masthead = document.getElementById('masthead');
const guide = document.getElementById('guide');
const miniGuide = document.getElementById('mini-guide');
const scrim = document.getElementById('scrim');

// -- Appearance ------------------------------------------------------------------------

export function applyTheme(theme = localStorage.getItem(THEME_KEY) ?? 'device') {
  const dark = theme === 'dark' || (theme === 'device' && matchMedia('(prefers-color-scheme: dark)').matches);
  document.documentElement.dataset.theme = dark ? 'dark' : 'light';
}

matchMedia('(prefers-color-scheme: dark)').addEventListener('change', () => applyTheme());

function setTheme(theme) {
  localStorage.setItem(THEME_KEY, theme);
  applyTheme(theme);
}

// -- Masthead ----------------------------------------------------------------------------

let searchInput;

function buildMasthead() {
  searchInput = h('input', {
    id: 'search-input',
    name: 'search_query',
    type: 'text',
    placeholder: 'Search',
    autocomplete: 'off',
    spellcheck: 'false',
    'aria-label': 'Search',
    role: 'combobox',
    'aria-autocomplete': 'list',
    'aria-expanded': 'false',
    'aria-controls': 'suggestions',
  });
  const clear = h(
    'button',
    { type: 'button', class: 'icon-button search-clear', 'aria-label': 'Clear search query', hidden: true },
    icon('close'),
  );
  const suggestions = h('ul', { id: 'suggestions', class: 'suggestions', role: 'listbox', hidden: true });
  const form = h(
    'form',
    { class: 'search', role: 'search', id: 'search-form' },
    h('div', { class: 'search-box' }, icon('search', 'icon search-leading'), searchInput, clear, suggestions),
    h('button', { type: 'submit', class: 'search-button', 'aria-label': 'Search', title: 'Search' }, icon('search')),
  );
  const settings = h(
    'button',
    { type: 'button', class: 'icon-button', 'aria-label': 'Settings', title: 'Settings' },
    icon('more'),
  );
  settings.addEventListener('click', (event) => {
    event.stopPropagation();
    const theme = localStorage.getItem(THEME_KEY) ?? 'device';
    showMenu(settings, [
      { icon: 'appearance', label: 'Use device theme', checked: theme === 'device', action: () => setTheme('device') },
      { icon: null, label: 'Dark theme', checked: theme === 'dark', action: () => setTheme('dark') },
      { icon: null, label: 'Light theme', checked: theme === 'light', action: () => setTheme('light') },
      { icon: 'back', label: 'Back to Sediment', action: () => location.assign('/') },
    ]);
  });
  const openSearch = h(
    'button',
    { type: 'button', class: 'icon-button open-search', 'aria-label': 'Search', title: 'Search' },
    icon('search'),
  );
  openSearch.addEventListener('click', () => {
    masthead.classList.add('searching');
    searchInput.focus();
  });
  const closeSearch = h(
    'button',
    { type: 'button', class: 'icon-button close-search', 'aria-label': 'Back' },
    icon('back'),
  );
  closeSearch.addEventListener('click', () => masthead.classList.remove('searching'));
  show(
    masthead,
    h(
      'div',
      { class: 'masthead-start' },
      h(
        'button',
        { type: 'button', class: 'icon-button', id: 'guide-button', 'aria-label': 'Guide', title: 'Guide', onclick: toggleGuide },
        icon('menu'),
      ),
      h('a', { class: 'logo', href: '#/', title: 'YouTube Home', 'aria-label': 'YouTube Home' }, logo(), h('span', { class: 'logo-text' }, 'YouTube')),
    ),
    h('div', { class: 'masthead-center' }, closeSearch, form),
    h('div', { class: 'masthead-end' }, openSearch, settings),
  );

  let timer = null;
  let controller = null;
  let active = -1;
  const setActive = (index) => {
    const options = [...suggestions.children];
    active = index;
    options.forEach((option, i) => option.classList.toggle('active', i === index));
    if (options[index]) {
      searchInput.value = options[index].dataset.value;
    }
  };
  const hide = () => {
    suggestions.hidden = true;
    searchInput.setAttribute('aria-expanded', 'false');
    active = -1;
  };
  const submit = (query) => {
    hide();
    const trimmed = query.trim();
    if (trimmed) {
      searchInput.blur();
      masthead.classList.remove('searching');
      navigate(`/results?search_query=${encodeURIComponent(trimmed)}`);
    }
  };
  searchInput.addEventListener('input', () => {
    clear.hidden = !searchInput.value;
    clearTimeout(timer);
    controller?.abort();
    const query = searchInput.value.trim();
    if (!query) {
      hide();
      return;
    }
    timer = setTimeout(async () => {
      controller = new AbortController();
      try {
        const { suggestions: found } = await app.suggestions(query, controller.signal);
        show(
          suggestions,
          found.slice(0, 12).map((value) =>
            h(
              'li',
              {
                role: 'option',
                'data-value': value,
                onmousedown: (event) => {
                  event.preventDefault();
                  submit(value);
                },
              },
              icon('search'),
              h('span', {}, value),
            ),
          ),
        );
        active = -1;
        suggestions.hidden = found.length === 0 || document.activeElement !== searchInput;
        searchInput.setAttribute('aria-expanded', String(!suggestions.hidden));
      } catch {
        hide();
      }
    }, SUGGEST_DELAY_MS);
  });
  searchInput.addEventListener('keydown', (event) => {
    const count = suggestions.children.length;
    if (suggestions.hidden || !count) {
      return;
    }
    if (event.key === 'ArrowDown') {
      event.preventDefault();
      setActive((active + 1) % count);
    } else if (event.key === 'ArrowUp') {
      event.preventDefault();
      setActive((active - 1 + count) % count);
    } else if (event.key === 'Escape') {
      hide();
    }
  });
  searchInput.addEventListener('blur', () => setTimeout(hide, 100));
  clear.addEventListener('click', () => {
    searchInput.value = '';
    clear.hidden = true;
    hide();
    searchInput.focus();
  });
  form.addEventListener('submit', (event) => {
    event.preventDefault();
    submit(searchInput.value);
  });
  document.addEventListener('keydown', (event) => {
    const target = event.target;
    const typing = target instanceof HTMLInputElement || target instanceof HTMLTextAreaElement;
    if (event.key === '/' && !typing) {
      event.preventDefault();
      searchInput.focus();
      searchInput.select();
    }
  });
}

/** Show `query` in the search box (on the results page). */
export function setSearchQuery(query) {
  searchInput.value = query;
  masthead.querySelector('.search-clear').hidden = !query;
}

// -- Guide -----------------------------------------------------------------------------------

/**
 * The guide is full (240px) on wide screens, mini (72px) on medium ones, and
 * a drawer over the page on narrow screens and on the watch page.
 */
function guideMode() {
  const { path } = currentRoute();
  if (path === '/watch' || innerWidth < 792) {
    return 'drawer';
  }
  if (innerWidth < 1313) {
    return 'mini';
  }
  return localStorage.getItem(GUIDE_KEY) === 'mini' ? 'mini' : 'full';
}

let drawerOpen = false;

export function layoutGuide() {
  const mode = guideMode();
  document.body.dataset.guide = mode;
  if (mode !== 'drawer') {
    drawerOpen = false;
  }
  document.body.classList.toggle('drawer-open', drawerOpen);
  scrim.hidden = !drawerOpen;
  markCurrent();
}

function toggleGuide() {
  const mode = guideMode();
  if (mode === 'drawer' || innerWidth < 1313) {
    drawerOpen = !drawerOpen;
  } else {
    localStorage.setItem(GUIDE_KEY, mode === 'full' ? 'mini' : 'full');
  }
  layoutGuide();
}

scrim.addEventListener('click', () => {
  drawerOpen = false;
  layoutGuide();
});

function entry(href, iconName, label, activeIcon = iconName) {
  return h(
    'a',
    { class: 'guide-entry', href, title: label, 'data-icon': iconName, 'data-active-icon': activeIcon },
    icon(iconName),
    h('span', {}, label),
  );
}

function buildGuide() {
  const channels = store.subscriptions;
  show(
    guide,
    h(
      'div',
      { class: 'guide-header' },
      h('button', { type: 'button', class: 'icon-button', 'aria-label': 'Guide', onclick: toggleGuide }, icon('menu')),
      h('a', { class: 'logo', href: '#/' }, logo(), h('span', { class: 'logo-text' }, 'YouTube')),
    ),
    h(
      'div',
      { class: 'guide-section' },
      entry('#/', 'homeOutline', 'Home', 'home'),
      entry('#/feed/subscriptions', 'subscriptions', 'Subscriptions'),
    ),
    h(
      'div',
      { class: 'guide-section' },
      h('a', { class: 'guide-title', href: '#/feed/you' }, 'You', icon('chevronRight')),
      entry('#/feed/history', 'history', 'History'),
      entry('#/feed/liked', 'like', 'Liked videos', 'liked'),
      entry('#/feed/downloads', 'download', 'Downloads'),
    ),
    channels.length > 0 &&
      h(
        'div',
        { class: 'guide-section' },
        h('h3', { class: 'guide-title' }, 'Subscriptions'),
        channels.map((channel) =>
          h(
            'a',
            { class: 'guide-entry', href: channelHref(channel.id), title: channel.name },
            avatar(channel, 24),
            h('span', {}, channel.name),
          ),
        ),
      ),
    // Back to Sediment, at the bottom left like a footer.
    h(
      'div',
      { class: 'guide-bottom' },
      h('a', { class: 'guide-entry', href: '/', title: 'Back to Sediment' }, icon('back'), h('span', {}, 'Sediment')),
      h('p', { class: 'guide-footer' }, 'Private: nothing you do here is sent to YouTube.'),
    ),
  );
  show(
    miniGuide,
    entry('#/', 'homeOutline', 'Home', 'home'),
    entry('#/feed/subscriptions', 'subscriptions', 'Subscriptions'),
    entry('#/feed/you', 'you', 'You'),
    entry('#/feed/downloads', 'download', 'Downloads'),
    h('a', { class: 'guide-entry mini-bottom', href: '/', title: 'Back to Sediment' }, icon('back'), h('span', {}, 'Sediment')),
  );
  for (const link of [...guide.querySelectorAll('a'), ...miniGuide.querySelectorAll('a')]) {
    link.addEventListener('click', () => {
      if (drawerOpen) {
        drawerOpen = false;
        layoutGuide();
      }
    });
  }
  markCurrent();
}

function markCurrent() {
  const { path } = currentRoute();
  const here = path === '/' ? '#/' : `#${path}`;
  for (const link of document.querySelectorAll('.guide-entry')) {
    const active = link.getAttribute('href') === here;
    link.classList.toggle('active', active);
    const name = active ? link.dataset.activeIcon : link.dataset.icon;
    if (name) {
      link.querySelector('svg')?.replaceWith(icon(name));
    }
  }
}

export function startShell() {
  applyTheme();
  buildMasthead();
  buildGuide();
  layoutGuide();
  onChange(buildGuide);
  addEventListener('resize', layoutGuide);
}
