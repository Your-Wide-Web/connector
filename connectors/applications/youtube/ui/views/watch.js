// The watch page: the player, the video's title and channel, its actions
// (like, share, download), description, comments, and suggestions on the side.

import { ApiError, app, cardOf, savedInfo } from '../lib/api.js';
import {
  avatar,
  channelHref,
  channelName,
  compactCard,
  copyLink,
  emptyState,
  infiniteScroll,
  menuButton,
  pausePrefetch,
  showMenu,
  toast,
  watchHref,
} from '../lib/components.js';
import { h, show } from '../lib/dom.js';
import { compact, longAgo } from '../lib/format.js';
import { icon } from '../lib/icons.js';
import { navigate } from '../lib/router.js';
import { onChange, refreshSaved, save, store } from '../lib/store.js';
import { createPlayer, theaterMode } from '../player/player.js';
import { subscribeButton } from './channel.js';

const imageUrl = (url) => `api/images?url=${encodeURIComponent(url)}`;

/** Details of a downloaded video from its saved metadata, when the app cannot be reached. */
async function offlineDetails(savedVideo) {
  const info = (await savedInfo(savedVideo)) ?? {};
  return {
    id: savedVideo.id,
    title: info.title ?? savedVideo.title,
    channel: { id: info.channel_id ?? null, name: info.channel ?? savedVideo.channel?.name },
    duration: info.duration ?? savedVideo.duration,
    views: typeof info.view_count === 'number' ? `${info.view_count.toLocaleString('en')} views` : null,
    viewsShort: compact(info.view_count),
    date: info.upload_date ? `${info.upload_date.slice(0, 4)}-${info.upload_date.slice(4, 6)}-${info.upload_date.slice(6)}` : null,
    likes: typeof info.like_count === 'number' ? compact(info.like_count) : null,
    description: { text: info.description ?? '', links: [] },
    related: [],
    commentsToken: null,
    offline: true,
  };
}

/** Text with YouTube's links: web links, timestamps, channels, hashtags. */
function richText(content, { videoId, onSeek }) {
  const text = content?.text ?? '';
  const links = [...(content?.links ?? [])].sort((a, b) => a.start - b.start);
  const parts = [];
  let at = 0;
  for (const link of links) {
    if (link.start < at) {
      continue;
    }
    parts.push(text.slice(at, link.start));
    const label = text.slice(link.start, link.start + link.length);
    if (link.url) {
      parts.push(h('a', { href: link.url, target: '_blank', rel: 'noopener noreferrer nofollow' }, label));
    } else if (link.seconds !== undefined && (!link.video || link.video === videoId)) {
      parts.push(
        h(
          'a',
          {
            href: watchHref(videoId, link.seconds),
            onclick: (event) => {
              event.preventDefault();
              onSeek(link.seconds);
            },
          },
          label,
        ),
      );
    } else if (link.video) {
      parts.push(h('a', { href: watchHref(link.video, link.seconds) }, label));
    } else if (link.channel) {
      parts.push(h('a', { href: channelHref(link.channel) }, label));
    } else if (link.search) {
      parts.push(h('a', { href: `#/results?search_query=${encodeURIComponent(link.search)}` }, label));
    } else {
      parts.push(label);
    }
    at = link.start + link.length;
  }
  parts.push(text.slice(at));
  return parts;
}

/** The video watched before this one, for the player's Previous button. */
let previousVideo = null;
let currentVideo = null;

export async function renderWatch(view, params, signal) {
  const id = params.get('v') ?? '';
  if (!/^[A-Za-z0-9_-]{11}$/.test(id)) {
    show(view, emptyState('notInterested', 'This video isn’t available', 'The link is not a YouTube video.'));
    return;
  }
  const startAt = Number(params.get('t')?.replace(/s$/, '')) || 0;
  if (currentVideo !== id) {
    previousVideo = currentVideo;
    currentVideo = id;
  }
  // The streams take the longest to resolve: ask for them first, in parallel
  // with the details (unless the video is downloaded).
  let media = store.savedVideo(id) ? null : app.media(id, signal);
  if (media) {
    media.catch(() => {});
    pausePrefetch(media);
  }
  // Opened directly (a link, a reload): the list of downloads may not be loaded yet.
  const savedVideo = store.savedVideo(id) ?? (await refreshSaved(), store.savedVideo(id));
  if (signal.aborted) {
    return;
  }
  if (savedVideo) {
    media = null;
  }

  const watch = h('div', { class: 'watch' });
  const theaterSlot = h('div', { class: 'theater-slot' });
  const playerSlot = h('div', { class: 'player-slot' });
  const primary = h('div', { class: 'watch-primary' }, playerSlot, h('div', { class: 'watch-loading' }, h('div', { class: 'line wide' }), h('div', { class: 'line' })));
  const secondary = h('div', { class: 'watch-secondary' });
  show(watch, theaterSlot, h('div', { class: 'watch-columns' }, primary, secondary));
  show(view, watch);

  let details;
  try {
    details = await app.video(id, signal);
  } catch (error) {
    if (error.name === 'AbortError') {
      return;
    }
    if (savedVideo) {
      details = await offlineDetails(savedVideo);
    } else {
      show(view, emptyState('notInterested', 'Video unavailable', error instanceof ApiError ? error.message : null));
      return;
    }
  }
  if (signal.aborted) {
    return;
  }
  document.title = `${details.title ?? id} - YouTube`;

  const thumbnail = imageUrl(`https://i.ytimg.com/vi/${id}/mqdefault.jpg`);
  const poster = details.thumbnail ?? savedVideo?.thumbnail ?? thumbnail;
  const card = {
    id,
    title: details.title,
    thumbnail,
    duration: details.duration,
    channel: details.channel,
  };
  const related = details.related ?? [];
  const next = related[0] ?? null;
  const resume = startAt || (details.position && details.duration && details.position < details.duration - 10 ? details.position : 0);

  let reported = false;
  const player = createPlayer({
    id,
    saved: savedVideo,
    media,
    poster,
    startAt: resume,
    duration: details.duration,
    title: details.title,
    channel: details.channel?.name,
    artwork: thumbnail,
    next,
    onNext: () => next && navigate(`/watch?v=${next.id}`),
    onPrevious: previousVideo && previousVideo !== id ? () => navigate(`/watch?v=${previousVideo}`) : null,
    onProgress: (position) => {
      reported = true;
      app.recordWatch(card, position).catch(() => {});
    },
    onTheater: (on) => placePlayer(on),
  });
  player.video.addEventListener('playing', () => {
    if (!reported) {
      reported = true;
      app.recordWatch(card, player.video.currentTime).catch(() => {});
    }
  }, { once: true });
  signal.addEventListener('abort', () => player.destroy());

  function placePlayer(theater) {
    watch.classList.toggle('theater', theater);
    (theater ? theaterSlot : playerSlot).append(player.element);
  }
  placePlayer(theaterMode());
  player.element.focus({ preventScroll: true });

  const seek = (seconds) => player.seek(seconds);
  show(
    primary,
    playerSlot,
    details.playable === false &&
      h('p', { class: 'watch-warning' }, details.reason ?? 'This video is unavailable.'),
    h('h1', { class: 'watch-title' }, details.title ?? id),
    h(
      'div',
      { class: 'watch-top-row' },
      owner(details.channel),
      actions(details, card, () => player.video.currentTime, signal),
    ),
    description(details, { videoId: id, onSeek: seek }),
    details.commentsToken ? comments(details.commentsToken, { videoId: id, onSeek: seek }, signal) : null,
  );
  renderRelated(secondary, id, related, details.relatedNext, signal);
}

function owner(channel) {
  if (!channel?.name) {
    return h('div', { class: 'owner' });
  }
  return h(
    'div',
    { class: 'owner' },
    channel.id ? h('a', { href: channelHref(channel.id), class: 'owner-avatar' }, avatar(channel, 40)) : avatar(channel, 40),
    h(
      'div',
      { class: 'owner-text' },
      channelName(channel),
      channel.subscribers && h('p', { class: 'owner-subscribers' }, channel.subscribers),
    ),
    channel.id && subscribeButton(channel),
  );
}

function actions(details, card, currentTime, signal) {
  const id = details.id;
  let liked = Boolean(details.liked);
  let disliked = Boolean(details.disliked);
  const likeButton = h('button', { type: 'button', class: 'segment like', title: 'I like this' });
  const dislikeButton = h('button', { type: 'button', class: 'segment dislike', title: 'I dislike this' });
  const renderLikes = () => {
    show(likeButton, icon(liked ? 'liked' : 'like'), details.likes && h('span', {}, details.likes));
    likeButton.setAttribute('aria-pressed', String(liked));
    likeButton.setAttribute('aria-label', 'like this video');
    show(dislikeButton, icon(disliked ? 'disliked' : 'dislike'));
    dislikeButton.setAttribute('aria-pressed', String(disliked));
    dislikeButton.setAttribute('aria-label', 'Dislike this video');
  };
  likeButton.addEventListener('click', async () => {
    liked = !liked;
    if (liked) {
      disliked = false;
    }
    renderLikes();
    try {
      await (liked ? app.like(cardOf(card)) : app.unlike(id));
      toast(liked ? 'Added to Liked videos' : 'Removed from Liked videos');
    } catch {
      liked = !liked;
      renderLikes();
    }
  });
  dislikeButton.addEventListener('click', async () => {
    disliked = !disliked;
    if (disliked) {
      liked = false;
    }
    renderLikes();
    try {
      await (disliked ? app.dislike(id) : app.undislike(id));
      if (disliked) {
        toast('You won’t see this video in your feed');
      }
    } catch {
      disliked = !disliked;
      renderLikes();
    }
  });
  renderLikes();

  const share = h('button', { type: 'button', class: 'pill-button', onclick: () => copyLink(`https://youtu.be/${id}`) }, icon('share'), h('span', {}, 'Share'));

  const download = h('button', { type: 'button', class: 'pill-button download-button' });
  const renderDownload = () => {
    const savedVideo = store.savedVideo(id);
    const job = store.job(id);
    const running = job && (job.state === 'queued' || job.state === 'running');
    if (savedVideo) {
      show(download, icon('downloaded'), h('span', {}, 'Downloaded'));
      download.disabled = true;
    } else if (running) {
      show(download, h('span', { class: 'progress-ring', style: `--progress:${Math.round((job.progress ?? 0) * 100)}%` }), h('span', {}, `Downloading ${Math.round((job.progress ?? 0) * 100)}%`));
      download.disabled = true;
    } else if (job?.state === 'done') {
      show(download, h('span', { class: 'spinner small' }), h('span', {}, 'Adding to library…'));
      download.disabled = true;
    } else {
      show(download, icon('download'), h('span', {}, job?.state === 'failed' ? 'Retry download' : 'Download'));
      download.disabled = false;
      download.title = job?.state === 'failed' ? `Download failed: ${job.error}` : 'Download to watch offline';
    }
  };
  download.addEventListener('click', async () => {
    download.disabled = true;
    try {
      await save(id, card);
      toast('Downloading… It will be in your Sediment library.');
    } catch (error) {
      toast(error instanceof ApiError ? error.message : 'Could not download');
    }
    renderDownload();
  });
  renderDownload();
  const stop = onChange(renderDownload);
  signal.addEventListener('abort', stop);
  refreshSaved();

  const more = menuButton(
    () => [
      { icon: 'link', label: 'Copy video URL at current time', action: () => copyLink(`https://youtu.be/${id}?t=${Math.floor(currentTime())}`) },
      { icon: 'external', label: 'Open on YouTube', action: () => window.open(`https://www.youtube.com/watch?v=${id}`, '_blank', 'noopener,noreferrer') },
    ],
    'More actions',
  );
  more.classList.add('round');

  return h(
    'div',
    { class: 'watch-actions' },
    h('div', { class: 'segmented' }, likeButton, h('span', { class: 'segment-divider' }), dislikeButton),
    share,
    download,
    more,
  );
}

function description(details, context) {
  const box = h('div', { class: 'description', tabindex: '0', role: 'button', 'aria-expanded': 'false' });
  const render = (expanded) => {
    box.classList.toggle('expanded', expanded);
    box.setAttribute('aria-expanded', String(expanded));
    box.setAttribute('role', expanded ? 'region' : 'button');
    const views = expanded ? details.views : details.viewsShort ? `${details.viewsShort} views` : details.views;
    const when = expanded ? details.date : longAgo(details.published) ?? details.date;
    show(
      box,
      h('p', { class: 'description-stats' }, [views, when].filter(Boolean).join('  ')),
      h('div', { class: 'description-text' }, richText(details.description, context)),
      details.offline && h('p', { class: 'muted' }, 'Offline: showing the details saved with the download.'),
      expanded
        ? h('button', { type: 'button', class: 'text-button less', onclick: (event) => { event.stopPropagation(); render(false); } }, 'Show less')
        : h('span', { class: 'description-more' }, '...more'),
    );
  };
  box.addEventListener('click', (event) => {
    if (!box.classList.contains('expanded') && !event.target.closest('a')) {
      render(true);
    }
  });
  box.addEventListener('keydown', (event) => {
    if ((event.key === 'Enter' || event.key === ' ') && !box.classList.contains('expanded')) {
      event.preventDefault();
      render(true);
    }
  });
  render(false);
  return box;
}

// -- Comments -------------------------------------------------------------------------------

function comment(item, context, { reply = false } = {}) {
  const author = item.author ?? {};
  const repliesBox = h('div', { class: 'replies' });
  let open = false;
  let loaded = false;
  const toggle =
    !reply && item.replies > 0 && item.repliesToken
      ? h('button', { type: 'button', class: 'replies-toggle' })
      : null;
  const renderToggle = () => {
    if (toggle) {
      show(toggle, icon(open ? 'collapse' : 'expand'), `${item.replies} ${item.replies === 1 ? 'reply' : 'replies'}`);
    }
  };
  toggle?.addEventListener('click', async () => {
    open = !open;
    renderToggle();
    repliesBox.hidden = !open;
    if (open && !loaded) {
      loaded = true;
      await loadReplies(repliesBox, item.repliesToken, context);
    }
  });
  renderToggle();
  return h(
    'div',
    { class: `comment${reply ? ' reply' : ''}` },
    author.id ? h('a', { href: channelHref(author.id) }, avatar(author, reply ? 24 : 40)) : avatar(author, reply ? 24 : 40),
    h(
      'div',
      { class: 'comment-body' },
      item.pinned && h('p', { class: 'comment-pinned' }, icon('pin'), item.pinned),
      h(
        'p',
        { class: 'comment-header' },
        h(
          author.id ? 'a' : 'span',
          { class: `comment-author${author.creator ? ' creator' : ''}`, href: author.id ? channelHref(author.id) : undefined },
          author.name,
          author.verified && icon('verified', 'icon verified'),
        ),
        h('span', { class: 'comment-time' }, item.published),
      ),
      h('div', { class: 'comment-text' }, richText(item.text, context)),
      h(
        'div',
        { class: 'comment-toolbar' },
        h('span', { class: 'comment-likes' }, icon('like'), item.likes && h('span', {}, item.likes)),
        h('span', { class: 'comment-dislike' }, icon('dislike')),
        item.hearted && h('span', { class: 'comment-heart', title: 'Hearted by the creator' }, icon('heart')),
      ),
      toggle,
      repliesBox,
    ),
  );
}

async function loadReplies(box, token, context) {
  const spinner = h('div', { class: 'spinner-row' }, h('span', { class: 'spinner small' }));
  box.append(spinner);
  try {
    const page = await app.comments(token);
    spinner.remove();
    box.append(...page.comments.map((item) => comment(item, context, { reply: true })));
    if (page.next) {
      const more = h('button', { type: 'button', class: 'replies-toggle more' }, icon('chevronRight'), 'Show more replies');
      more.addEventListener('click', () => {
        more.remove();
        loadReplies(box, page.next, context);
      });
      box.append(more);
    }
  } catch {
    spinner.remove();
    box.append(h('p', { class: 'muted' }, 'Replies could not be loaded.'));
  }
}

function comments(token, context, signal) {
  const section = h('section', { class: 'comments', 'aria-label': 'Comments' });
  const list = h('div', { class: 'comment-list' });
  const sentinel = h('div', { class: 'sentinel spinner-row' }, h('span', { class: 'spinner' }));
  let next = token;
  let header = null;
  let stop = () => {};

  const load = async () => {
    if (!next) {
      return false;
    }
    let page;
    try {
      page = await app.comments(next);
    } catch {
      list.append(h('p', { class: 'muted' }, 'Comments could not be loaded.'));
      return false;
    }
    if (!header) {
      header = commentsHeader(page, (sortToken) => {
        next = sortToken;
        list.replaceChildren();
        header.remove();
        header = null;
        section.append(sentinel);
        stop();
        start();
      });
      section.prepend(header);
    }
    list.append(...page.comments.map((item) => comment(item, context)));
    next = page.next;
    if (!next) {
      sentinel.remove();
      if (!list.children.length) {
        list.append(h('p', { class: 'muted' }, 'Comments are turned off or there are none yet.'));
      }
    }
    return Boolean(next);
  };
  const start = () => {
    stop = infiniteScroll(sentinel, load);
  };
  show(section, list, sentinel);
  start();
  signal.addEventListener('abort', () => stop());
  return section;
}

function commentsHeader(page, onSort) {
  const sort = h('button', { type: 'button', class: 'text-button sort-button', 'aria-haspopup': 'menu' }, icon('sort'), 'Sort by');
  sort.addEventListener('click', (event) => {
    event.stopPropagation();
    showMenu(
      sort,
      page.sort.map((option) => ({
        label: option.label === 'Top' ? 'Top comments' : option.label === 'Newest' ? 'Newest first' : option.label,
        checked: option.selected,
        action: () => onSort(option.token),
      })),
    );
  });
  return h(
    'div',
    { class: 'comments-header' },
    h('h2', {}, `${page.count ?? ''} Comments`.trim()),
    page.sort.length > 0 && sort,
  );
}

// -- Suggestions ---------------------------------------------------------------------------------

function renderRelated(secondary, id, related, nextToken, signal) {
  const list = h('div', { class: 'related' }, related.map((video) => compactCard(video)));
  const sentinel = h('div', { class: 'sentinel spinner-row' }, h('span', { class: 'spinner' }));
  show(secondary, list, nextToken && sentinel);
  let next = nextToken;
  const seen = new Set(related.map((video) => video.id));
  const stop = infiniteScroll(sentinel, async () => {
    if (!next) {
      return false;
    }
    try {
      const page = await app.related(id, next);
      next = page.next;
      list.append(
        ...page.related.filter((video) => !seen.has(video.id)).map((video) => {
          seen.add(video.id);
          return compactCard(video);
        }),
      );
    } catch {
      return false;
    }
    return Boolean(next);
  });
  signal.addEventListener('abort', stop);
}
