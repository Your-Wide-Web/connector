// A channel page: banner, avatar, name, subscribe button, then its videos.

import { ApiError, app } from '../lib/api.js';
import { avatar, emptyState, gridCard, infiniteScroll, skeletonGrid, toast } from '../lib/components.js';
import { h, show } from '../lib/dom.js';
import { setSubscribed, store } from '../lib/store.js';

/** The Subscribe / Subscribed button of a channel. */
export function subscribeButton(channel) {
  const button = h('button', { type: 'button', class: 'subscribe-button' });
  const render = () => {
    const subscribed = store.isSubscribed(channel.id);
    button.classList.toggle('subscribed', subscribed);
    show(button, subscribed ? 'Subscribed' : 'Subscribe');
    button.setAttribute('aria-pressed', String(subscribed));
  };
  button.addEventListener('click', async () => {
    const subscribed = !store.isSubscribed(channel.id);
    button.disabled = true;
    try {
      await setSubscribed(channel, subscribed);
      toast(subscribed ? 'Subscription added' : 'Subscription removed');
    } catch (error) {
      toast(error instanceof ApiError ? error.message : 'Could not change the subscription');
    } finally {
      button.disabled = false;
      render();
    }
  });
  render();
  return button;
}

export async function renderChannel(view, id, signal) {
  show(view, skeletonGrid(8));
  let page;
  try {
    page = await app.channel(id, null, signal);
  } catch (error) {
    if (error.name === 'AbortError') {
      return;
    }
    show(view, emptyState('notInterested', 'This channel is unavailable', error instanceof ApiError ? error.message : null));
    return;
  }
  const channel = { id, name: page.name, avatar: page.avatar };
  const grid = h('div', { class: 'video-grid channel-grid' }, page.videos.map((video) => gridCard(video, { showChannel: false })));
  const sentinel = h('div', { class: 'sentinel spinner-row' }, h('span', { class: 'spinner' }));
  const about = [page.handle, page.subscribers, page.videoCount].filter(Boolean).join(' • ');
  const description = page.description.split('\n')[0];
  show(
    view,
    h(
      'div',
      { class: 'channel-page' },
      page.banner && h('div', { class: 'channel-banner' }, h('img', { src: page.banner, alt: '' })),
      h(
        'header',
        { class: 'channel-header' },
        avatar(channel, 160),
        h(
          'div',
          { class: 'channel-info' },
          h('h1', {}, page.name),
          about && h('p', { class: 'channel-meta' }, about),
          description && h('p', { class: 'channel-description' }, description, page.description.includes('\n') && h('span', { class: 'more' }, ' ...more')),
          h('div', { class: 'channel-actions' }, subscribeButton(channel)),
        ),
      ),
      h('div', { class: 'channel-tabs', role: 'tablist' }, h('span', { class: 'channel-tab selected', role: 'tab', 'aria-selected': 'true' }, 'Videos')),
      page.videos.length ? grid : emptyState('playCircleOutline', 'This channel has no videos', null),
      page.next && sentinel,
    ),
  );
  let next = page.next;
  const stop = infiniteScroll(sentinel, async () => {
    if (!next) {
      return false;
    }
    try {
      const more = await app.channel(id, next);
      next = more.next;
      grid.append(...more.videos.map((video) => gridCard({ ...video, channel }, { showChannel: false })));
    } catch {
      return false;
    }
    return Boolean(next);
  });
  signal.addEventListener('abort', stop);
}
