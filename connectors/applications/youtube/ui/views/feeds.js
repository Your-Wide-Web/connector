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
import { onChange, refreshSaved, save, store } from '../lib/store.js';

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

/**
 * The layout of the user's lists (History, Liked videos, Downloads): the
 * title, then the videos on the left and the page's actions on the right,
 * both starting at the same height.
 */
function listPage(title, main, ...side) {
  return h(
    'div',
    { class: 'list-page' },
    h('h1', { class: 'list-page-title' }, title),
    h('div', { class: 'list-page-body' }, h('div', { class: 'list-page-main' }, main), h('aside', { class: 'list-page-side' }, side)),
  );
}

function sideButton(iconName, label, onclick) {
  return h('button', { type: 'button', class: 'side-action', onclick }, icon(iconName), h('span', {}, label));
}

function sideStats(...lines) {
  return h('div', { class: 'side-stats' }, lines.filter(Boolean).map((line) => h('p', {}, line)));
}

function totalDuration(videos) {
  const seconds = videos.reduce((sum, video) => sum + (video.duration ?? 0), 0);
  if (!seconds) {
    return null;
  }
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.round((seconds % 3600) / 60);
  return hours ? `${hours} h ${minutes} min` : `${minutes} min`;
}

function playAll(videos) {
  return videos.length > 0 && h('a', { class: 'pill-button primary play-all', href: `#/watch?v=${videos[0].id}` }, icon('play'), 'Play all');
}

export async function renderHistory(view, signal) {
  show(view, listPage('Watch history', h('p', { class: 'loading-line' })));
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
    show(
      view,
      listPage(
        'Watch history',
        videos.length ? list : emptyState('history', 'This list has no videos', 'Videos you watch appear here.'),
        sideButton('trash', 'Clear all watch history', async () => {
          if (confirm('Clear all watch history? Your home feed is built from it.')) {
            await app.forget();
            renderHistory(view, signal);
          }
        }),
        h('p', { class: 'side-note' }, 'Your history stays on this box. It builds your home feed and is never sent to YouTube.'),
      ),
    );
  } catch (error) {
    failed(view, error);
  }
}

export async function renderLiked(view, signal) {
  show(view, listPage('Liked videos', h('p', { class: 'loading-line' })));
  try {
    const { videos } = await app.liked();
    if (signal.aborted) {
      return;
    }
    show(
      view,
      listPage(
        'Liked videos',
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
          : emptyState('like', 'No liked videos yet', 'Videos you like appear here.'),
        sideStats(`${videos.length} ${videos.length === 1 ? 'video' : 'videos'}`, totalDuration(videos)),
        playAll(videos),
        h('p', { class: 'side-note' }, 'Your likes stay on this box and shape your home feed.'),
      ),
    );
  } catch (error) {
    failed(view, error);
  }
}

/** A download in progress, waiting or failed, shaped like the videos below it. */
function jobRow(job) {
  const video = job.card ?? { id: job.video };
  const percent = Math.round((job.progress ?? 0) * 100);
  const status = {
    queued: 'Waiting to download',
    running: `Downloading… ${percent}%`,
    done: 'Adding to your library…',
    failed: 'Download failed',
  }[job.state];
  const retry = h('button', { type: 'button', class: 'pill-button', onclick: () => save(job.video, job.card) }, icon('replay'), 'Retry');
  return h(
    'div',
    { class: `list-card job-card ${job.state}`, 'data-video': job.video },
    h(
      'a',
      { class: 'thumbnail', href: `#/watch?v=${job.video}`, tabindex: '-1', 'aria-hidden': 'true' },
      h('img', { src: video.thumbnail ?? app.thumbnailUrl(job.video), alt: '', loading: 'lazy' }),
      h(
        'span',
        { class: 'job-overlay' },
        job.state === 'failed' ? icon('notInterested', 'icon') : h('span', { class: 'progress-ring large', style: `--progress:${percent}%` }),
      ),
      h('span', { class: 'job-progress', style: `--progress:${job.state === 'queued' ? 0 : percent}%` }),
    ),
    h(
      'div',
      { class: 'card-text' },
      h('h3', { class: 'card-title' }, h('a', { href: `#/watch?v=${job.video}` }, video.title ?? 'Video')),
      video.channel?.name && h('div', { class: 'card-channel' }, video.channel.name),
      h('p', { class: `job-status ${job.state}`, role: 'status' }, status),
      job.state === 'failed' && job.error && h('p', { class: 'job-error' }, job.error),
      job.state === 'failed' && h('div', { class: 'job-actions' }, retry),
    ),
  );
}

export function renderDownloads(view, signal) {
  const render = () => {
    const jobs = store.jobs.filter(
      (job) => job.state !== 'done' || !store.savedVideo(job.video),
    );
    const videos = store.saved;
    const total = videos.reduce((sum, video) => sum + (video.size ?? 0), 0);
    show(
      view,
      listPage(
        'Downloads',
        [
          jobs.length > 0 &&
            h('section', { class: 'downloading' }, h('h2', { class: 'section-title' }, 'Downloading'), h('div', { class: 'results' }, jobs.map(jobRow))),
          videos.length
            ? h(
                'section',
                {},
                jobs.length > 0 && h('h2', { class: 'section-title' }, 'Downloaded'),
                h(
                  'div',
                  { class: 'results' },
                  videos.map((video) => listCard({ ...video, published: video.storedAt ? `Downloaded ${ago(video.storedAt)}` : null })),
                ),
              )
            : !jobs.length && emptyState('download', 'No downloads', 'Videos you download play without the internet.'),
        ],
        sideStats(
          `${videos.length} ${videos.length === 1 ? 'video' : 'videos'}`,
          total > 0 && bytes(total),
          totalDuration(videos),
        ),
        playAll(videos),
        h('p', { class: 'side-note' }, 'Downloads are kept in your Sediment library and play without the internet.'),
      ),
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
