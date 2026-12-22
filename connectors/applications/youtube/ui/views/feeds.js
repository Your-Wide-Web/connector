// The user's pages: subscriptions, history, liked videos, downloads, and "You".

import { ApiError, app } from '../lib/api.js';
import {
  avatar,
  channelHref,
  emptyState,
  gridCard,
  listCard,
  skeletonGrid,
} from '../lib/components.js';
import { h, show } from '../lib/dom.js';
import { ago, bytes } from '../lib/format.js';
import { icon } from '../lib/icons.js';
import { onChange, refreshSaved, store } from '../lib/store.js';

function failed(view, error) {
  if (error.name !== 'AbortError') {
    show(view, emptyState('notInterested', 'Something went wrong', error instanceof ApiError ? error.message : null));
  }
}

function pageTitle(text, ...actions) {
  return h('div', { class: 'page-title' }, h('h1', {}, text), actions);
}

export async function renderSubscriptions(view, signal) {
  show(view, pageTitle('Latest'), skeletonGrid());
  try {
    const { videos } = await app.subscriptionVideos(signal);
    const channels = store.subscriptions;
    show(
      view,
      channels.length > 0 &&
        h(
          'div',
          { class: 'subscription-strip' },
          channels.map((channel) =>
            h('a', { class: 'subscription-chip', href: channelHref(channel.id), title: channel.name }, avatar(channel, 64), h('span', {}, channel.name)),
          ),
        ),
      pageTitle('Latest'),
      videos.length
        ? h('div', { class: 'video-grid' }, videos.map((video) => gridCard(video)))
        : emptyState(
            'subscriptions',
            channels.length ? 'No new videos' : 'Don’t miss new videos',
            channels.length ? 'New videos from your subscriptions appear here.' : 'Subscribe to channels: their latest videos appear here and in your home feed. Subscriptions stay on this box.',
          ),
    );
  } catch (error) {
    failed(view, error);
  }
}

export async function renderHistory(view, signal) {
  show(view, pageTitle('Watch history'));
  try {
    const { videos } = await app.history();
    if (signal.aborted) {
      return;
    }
    const list = h(
      'div',
      { class: 'results' },
      videos.map((video) =>
        listCard(video, {
          menuItems: [
            {
              icon: 'trash',
              label: 'Remove from watch history',
              action: async () => {
                await app.forget(video.id);
                list.querySelector(`[data-video="${video.id}"]`)?.remove();
              },
            },
          ],
        }),
      ),
    );
    const clear = h('button', { type: 'button', class: 'text-button' }, icon('trash'), 'Clear all watch history');
    clear.addEventListener('click', async () => {
      if (confirm('Clear all watch history? Your home feed is built from it.')) {
        await app.forget();
        renderHistory(view, signal);
      }
    });
    show(
      view,
      h(
        'div',
        { class: 'history-page' },
        h('div', {}, pageTitle('Watch history'), videos.length ? list : emptyState('history', 'This list has no videos.', 'Videos you watch appear here. History stays on this box.')),
        h('aside', { class: 'history-side' }, clear, h('p', {}, 'Your history is kept on this box only. It builds your home feed.')),
      ),
    );
  } catch (error) {
    failed(view, error);
  }
}

export async function renderLiked(view, signal) {
  try {
    const { videos } = await app.liked();
    if (signal.aborted) {
      return;
    }
    show(
      view,
      pageTitle('Liked videos', h('span', { class: 'count' }, `${videos.length} videos`)),
      videos.length
        ? h(
            'div',
            { class: 'results' },
            videos.map((video) =>
              listCard(video, {
                menuItems: [
                  {
                    icon: 'trash',
                    label: 'Remove from Liked videos',
                    action: async () => {
                      await app.unlike(video.id);
                      renderLiked(view, signal);
                    },
                  },
                ],
              }),
            ),
          )
        : emptyState('like', 'No liked videos yet', 'Videos you like appear here. Likes stay on this box.'),
    );
  } catch (error) {
    failed(view, error);
  }
}

export function renderDownloads(view, signal) {
  const render = () => {
    const active = store.jobs.filter((job) => job.state === 'queued' || job.state === 'running');
    const failedJobs = store.jobs.filter((job) => job.state === 'failed');
    const videos = store.saved;
    const total = videos.reduce((sum, video) => sum + (video.size ?? 0), 0);
    show(
      view,
      pageTitle('Downloads', total > 0 && h('span', { class: 'count' }, `${videos.length} videos • ${bytes(total)}`)),
      (active.length > 0 || failedJobs.length > 0) &&
        h(
          'ul',
          { class: 'jobs' },
          [...active, ...failedJobs].map((job) =>
            h(
              'li',
              { class: `job ${job.state}` },
              h('a', { href: `#/watch?v=${job.video}` }, h('img', { src: app.thumbnailUrl(job.video), alt: '' })),
              h(
                'div',
                {},
                h('a', { href: `#/watch?v=${job.video}` }, job.video),
                job.state === 'failed'
                  ? h('p', { class: 'error' }, `Download failed: ${job.error}`)
                  : h('progress', { max: 1, value: job.progress, 'aria-label': 'Download progress' }),
              ),
            ),
          ),
        ),
      videos.length
        ? h(
            'div',
            { class: 'results' },
            videos.map((video) => {
              const card = listCard({ ...video, published: video.storedAt ? `Downloaded ${ago(video.storedAt)}` : null });
              return card;
            }),
          )
        : emptyState('download', 'No downloads', 'Videos you download are kept in your Sediment library and play without the internet.'),
    );
  };
  render();
  refreshSaved();
  const stop = onChange(render);
  signal.addEventListener('abort', stop);
}

export async function renderYou(view, signal) {
  try {
    const [history, liked] = await Promise.all([app.history(), app.liked()]);
    if (signal.aborted) {
      return;
    }
    const shelf = (title, href, videos) =>
      h(
        'section',
        { class: 'shelf' },
        h('div', { class: 'shelf-title' }, h('h2', {}, title), h('a', { class: 'pill-button', href }, 'View all')),
        videos.length
          ? h('div', { class: 'shelf-row' }, videos.slice(0, 10).map((video) => gridCard(video)))
          : h('p', { class: 'muted' }, 'Nothing yet.'),
      );
    show(
      view,
      pageTitle('You'),
      shelf('History', '#/feed/history', history.videos),
      shelf('Liked videos', '#/feed/liked', liked.videos),
      shelf('Downloads', '#/feed/downloads', store.saved),
    );
  } catch (error) {
    failed(view, error);
  }
}
