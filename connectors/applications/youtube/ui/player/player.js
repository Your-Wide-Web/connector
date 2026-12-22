// The video player: YouTube's controls on top of a <video> element. Streams
// come from the app (DASH with quality choice, or the 360p file as a
// fallback) or, for downloaded videos, from Sediment's library.

import { app } from '../lib/api.js';
import { h, show } from '../lib/dom.js';
import { duration as formatTime } from '../lib/format.js';
import { icon } from '../lib/icons.js';
import { DashEngine, canPlay } from './dash.js';

const SETTINGS_KEY = 'youtube.player';
const HIDE_CONTROLS_MS = 3000;
const PROGRESS_REPORT_MS = 10_000;
const AUTOPLAY_SECONDS = 8;
const SPEEDS = [0.25, 0.5, 0.75, 1, 1.25, 1.5, 1.75, 2];
/** Highest quality picked automatically, unless the screen needs more. */
const AUTO_MAX_HEIGHT = 2160;
/** How often the automatic quality is reconsidered, in milliseconds. */
const AUTO_CHECK_MS = 5000;

function loadSettings() {
  try {
    return { volume: 1, muted: false, autoplay: true, captions: false, theater: false, ...JSON.parse(localStorage.getItem(SETTINGS_KEY) ?? '{}') };
  } catch {
    return { volume: 1, muted: false, autoplay: true, captions: false, theater: false };
  }
}

const settings = loadSettings();

function saveSettings() {
  localStorage.setItem(SETTINGS_KEY, JSON.stringify(settings));
}

export function theaterMode() {
  return settings.theater;
}

function qualityLabel(height, fps) {
  const rate = fps && fps > 30 ? Math.round(fps) : '';
  const tag = height >= 2160 ? ' 4K' : height >= 1440 ? ' HD' : height >= 720 ? ' HD' : '';
  return `${height}p${rate}${tag}`;
}

/** How much a video codec is preferred (higher is better), at a given height. */
function videoPreference(format) {
  const avc = format.mime.includes('avc1');
  const vp9 = format.mime.includes('vp9') || format.mime.includes('vp09');
  // H.264 is decoded in hardware almost everywhere, up to 1080p; above,
  // only VP9 and AV1 exist, and VP9 is cheaper to decode.
  if (format.height <= 1080) {
    return avc ? 3 : vp9 ? 2 : 1;
  }
  return vp9 ? 2 : 1;
}

/** The best playable video format per height, highest first. */
function videoLadder(formats) {
  const byHeight = new Map();
  for (const format of formats) {
    if (format.kind !== 'video' || !format.height || !canPlay(format)) {
      continue;
    }
    const current = byHeight.get(format.height);
    const better =
      !current ||
      videoPreference(format) > videoPreference(current) ||
      (videoPreference(format) === videoPreference(current) && (format.bitrate ?? 0) > (current.bitrate ?? 0));
    if (better) {
      byHeight.set(format.height, format);
    }
  }
  return [...byHeight.values()].sort((a, b) => b.height - a.height);
}

/** The best playable audio format per language, the original language first. Opus is preferred. */
function audioTracks(formats) {
  const byLanguage = new Map();
  const score = (format) => (format.mime.includes('opus') ? 1e6 : 0) + (format.bitrate ?? 0);
  for (const format of formats) {
    if (format.kind !== 'audio' || !canPlay(format)) {
      continue;
    }
    const key = format.language ?? 'default';
    const current = byLanguage.get(key);
    if (!current || score(format) > score(current)) {
      byLanguage.set(key, format);
    }
  }
  return [...byLanguage.values()].sort((a, b) => Number(b.default) - Number(a.default));
}

function languageName(code) {
  try {
    return new Intl.DisplayNames(['en'], { type: 'language' }).of(code) ?? code;
  } catch {
    return code;
  }
}

/**
 * A player for video `id`.
 * Options: `saved` (a downloaded video: play its file), `startAt` (seconds),
 * `media` (a promise of the streams, requested early), `poster`, `title`,
 * `channel`, `artwork`, `next` (the card played next), `onNext`,
 * `onPrevious`, `onProgress(seconds)`, `onTheater(on)`.
 */
export function createPlayer(options) {
  const { id, saved } = options;
  const video = h('video', {
    class: 'player-video',
    playsinline: true,
    preload: 'auto',
    'data-source': saved ? 'saved' : 'live',
    // The thumbnail shows while the streams load, like on YouTube.
    poster: options.poster,
  });
  video.volume = settings.volume;
  video.muted = settings.muted;

  const element = h('div', { class: 'player', tabindex: '0', 'aria-label': 'Video player' });
  const spinner = h('div', { class: 'player-spinner', hidden: true }, h('span', { class: 'spinner large' }));
  const bezel = h('div', { class: 'player-bezel', hidden: true });
  const message = h('div', { class: 'player-message', role: 'alert', hidden: true });
  const tooltip = h('div', { class: 'progress-tooltip', hidden: true });
  const buffered = h('div', { class: 'progress-buffered' });
  const played = h('div', { class: 'progress-played' });
  const hovered = h('div', { class: 'progress-hover' });
  const scrubber = h('div', { class: 'progress-scrubber' });
  const progress = h(
    'div',
    { class: 'progress', role: 'slider', tabindex: '-1', 'aria-label': 'Seek slider', 'aria-valuemin': '0' },
    h('div', { class: 'progress-track' }, buffered, hovered, played),
    scrubber,
  );
  const button = (name, label, onclick, className = '') =>
    h('button', { type: 'button', class: `player-button ${className}`, 'aria-label': label, title: label, onclick }, icon(name));

  const playButton = button('play', 'Play (k)', () => togglePlay());
  const previousButton = button('previous', 'Previous (SHIFT+p)', () => previous(), 'previous-button');
  const nextButton = button('next', 'Next (SHIFT+n)', () => options.onNext?.(), 'next-button');
  nextButton.disabled = !options.next;
  const muteButton = button('volume', 'Mute (m)', () => toggleMute());
  const volumeSlider = h('input', {
    class: 'volume-slider',
    type: 'range',
    min: '0',
    max: '1',
    step: '0.01',
    'aria-label': 'Volume',
  });
  const time = h('div', { class: 'player-time' }, h('span', { class: 'current' }, '0:00'), h('span', { class: 'separator' }, ' / '), h('span', { class: 'total' }, formatTime(options.duration) ?? '0:00'));
  const captionsButton = button('captions', 'Subtitles/closed captions (c)', () => toggleCaptions(), 'captions-button');
  const settingsButton = button('settings', 'Settings', () => toggleMenu(), 'settings-button');
  const theaterButton = button(settings.theater ? 'theaterExit' : 'theater', 'Theater mode (t)', () => toggleTheater(), 'theater-button');
  const fullscreenButton = button('fullscreen', 'Full screen (f)', () => toggleFullscreen());
  const menu = h('div', { class: 'settings-menu', role: 'menu', hidden: true });
  const endscreen = h('div', { class: 'endscreen', hidden: true });

  show(
    element,
    video,
    spinner,
    bezel,
    message,
    endscreen,
    h('div', { class: 'player-gradient' }),
    h(
      'div',
      { class: 'player-chrome' },
      tooltip,
      progress,
      h(
        'div',
        { class: 'player-controls' },
        h(
          'div',
          { class: 'controls-left' },
          h('div', { class: 'control-pill round' }, playButton),
          h('div', { class: 'control-pill' }, previousButton, nextButton),
          h('div', { class: 'control-pill volume' }, muteButton, h('div', { class: 'volume-panel' }, volumeSlider)),
          h('div', { class: 'control-pill time-pill' }, time),
        ),
        h(
          'div',
          { class: 'controls-right control-pill' },
          captionsButton,
          settingsButton,
          theaterButton,
          fullscreenButton,
        ),
      ),
    ),
    menu,
  );

  // -- State --------------------------------------------------------------------------

  let engine = null;
  let media = null;
  let ladder = [];
  let audios = [];
  let quality = 'auto';
  let audio = null;
  let captionTracks = [];
  let captionTrack = null;
  let destroyed = false;
  let hideTimer = null;
  let reportTimer = null;
  let autoTimer = null;
  let countdown = null;
  let scrubbing = false;
  let closedByClick = false;

  // -- Sources ----------------------------------------------------------------------------

  async function load() {
    if (saved) {
      video.src = saved.videoUrl;
      video.currentTime = options.startAt ?? 0;
      return;
    }
    spinner.hidden = false;
    try {
      // Requested by the page as soon as it opened, in parallel with the details.
      media = await (options.media ?? app.media(id));
      options.media = null;
    } catch (error) {
      options.media = null;
      if (!destroyed) {
        fail(error.message ?? 'This video is unavailable.');
      }
      return;
    }
    if (destroyed) {
      return;
    }
    ladder = videoLadder(media.formats);
    audios = audioTracks(media.formats);
    audio = audios[0] ?? null;
    setupCaptions(media.captions);
    if (ladder.length && audio) {
      await startDash(pickAuto(), options.startAt ?? 0);
    } else {
      playMuxed(options.startAt ?? 0);
    }
  }

  async function startDash(format, at) {
    engine?.destroy();
    engine = new DashEngine(video, {
      urlFor: (f) => app.formatUrl(id, f.itag),
      duration: media.duration,
      videoFormat: format,
      audioFormat: audio,
      onError: (error) => {
        console.warn("adaptive playback failed, falling back to 360p:", error);
        // Fall back to the single 360p file where playback stopped.
        if (!destroyed) {
          engine = null;
          ladder = [];
          playMuxed(video.currentTime);
        }
      },
    });
    try {
      await engine.start(at);
    } catch {
      engine?.onError?.();
      return;
    }
    autoTimer = setInterval(checkAuto, AUTO_CHECK_MS);
    playWhenReady();
  }

  function playMuxed(at) {
    clearInterval(autoTimer);
    video.src = app.streamUrl(id);
    video.currentTime = at;
    playWhenReady();
  }

  function playWhenReady() {
    video.play().catch(() => {
      // Autoplay blocked by the browser: wait for the user.
      element.dataset.state = 'paused';
    });
  }

  function fail(text) {
    spinner.hidden = true;
    show(message, icon('notInterested', 'icon large'), h('p', {}, text), h('button', { type: 'button', class: 'pill-button', onclick: () => { message.hidden = true; load(); } }, 'Retry'));
    message.hidden = false;
  }

  /** The quality that fits the player's size and the measured bandwidth. */
  function pickAuto() {
    const wanted = Math.min(AUTO_MAX_HEIGHT, element.clientHeight * (devicePixelRatio || 1));
    let index = ladder.findLastIndex((format) => format.height >= wanted * 0.9);
    if (index < 0) {
      index = 0;
    }
    const bandwidth = engine?.bandwidth;
    while (bandwidth && index < ladder.length - 1 && (ladder[index].bitrate ?? 0) * 1000 * 1.5 > bandwidth) {
      index += 1;
    }
    return ladder[index];
  }

  function checkAuto() {
    if (quality !== 'auto' || !engine || video.paused) {
      return;
    }
    const best = pickAuto();
    if (best && best.itag !== engine.videoFormat.itag) {
      engine.setVideoFormat(best).catch(() => {});
    }
  }

  function setQuality(choice) {
    quality = choice;
    if (!engine) {
      return;
    }
    const format = choice === 'auto' ? pickAuto() : ladder.find((f) => f.itag === choice);
    if (format) {
      engine.setVideoFormat(format).catch((error) => {
        console.warn('quality change failed, restarting playback:', error);
        startDash(format, video.currentTime);
      });
    }
  }

  function setAudio(format) {
    audio = format;
    if (engine) {
      startDash(engine.videoFormat, video.currentTime);
    }
  }

  // -- Captions ------------------------------------------------------------------------------

  function setupCaptions(list) {
    captionTracks = list.map((caption) => {
      const track = h('track', {
        kind: 'subtitles',
        label: caption.label,
        srclang: caption.language,
        src: app.captionUrl(id, caption.id),
      });
      video.append(track);
      return { caption, track };
    });
    captionsButton.hidden = captionTracks.length === 0;
    if (settings.captions && captionTracks.length) {
      setCaption(preferredCaption());
    }
    updateCaptions();
  }

  function preferredCaption() {
    const language = (settings.captionLanguage ?? navigator.language ?? 'en').split('-')[0];
    return (
      captionTracks.find((entry) => entry.caption.language === language && !entry.caption.auto) ??
      captionTracks.find((entry) => !entry.caption.auto) ??
      captionTracks[0]
    );
  }

  function setCaption(entry) {
    captionTrack = entry ?? null;
    for (const { track } of captionTracks) {
      track.track.mode = entry && track === entry.track ? 'showing' : 'disabled';
    }
    if (entry) {
      settings.captionLanguage = entry.caption.language;
    }
    settings.captions = Boolean(entry);
    saveSettings();
    updateCaptions();
  }

  function toggleCaptions() {
    if (!captionTracks.length) {
      return;
    }
    setCaption(captionTrack ? null : preferredCaption());
    flash('captions');
  }

  function updateCaptions() {
    captionsButton.classList.toggle('on', Boolean(captionTrack));
    captionsButton.setAttribute('aria-pressed', String(Boolean(captionTrack)));
  }

  // -- Controls ----------------------------------------------------------------------------------

  function togglePlay() {
    if (!endscreen.hidden) {
      cancelCountdown();
    }
    if (video.paused || video.ended) {
      video.play().catch(() => {});
      flash('play');
    } else {
      video.pause();
      flash('pause');
    }
  }

  function flash(name) {
    show(bezel, icon(name, 'icon'));
    bezel.hidden = false;
    bezel.classList.remove('animate');
    void bezel.offsetWidth;
    bezel.classList.add('animate');
  }

  function toggleMute() {
    video.muted = !video.muted || video.volume === 0;
    if (!video.muted && video.volume === 0) {
      video.volume = 0.5;
    }
  }

  function updateVolume() {
    const level = video.muted ? 0 : video.volume;
    volumeSlider.value = String(level);
    volumeSlider.style.setProperty('--level', `${level * 100}%`);
    muteButton.replaceChildren(icon(level === 0 ? 'muted' : level < 0.5 ? 'volumeLow' : 'volume'));
    muteButton.setAttribute('aria-label', video.muted ? 'Unmute (m)' : 'Mute (m)');
    settings.volume = video.volume;
    settings.muted = video.muted;
    saveSettings();
  }

  function toggleTheater() {
    settings.theater = !settings.theater;
    saveSettings();
    theaterButton.replaceChildren(icon(settings.theater ? 'theaterExit' : 'theater'));
    theaterButton.setAttribute('aria-label', settings.theater ? 'Default view (t)' : 'Theater mode (t)');
    options.onTheater?.(settings.theater);
  }

  function toggleFullscreen() {
    if (document.fullscreenElement) {
      document.exitFullscreen();
    } else {
      element.requestFullscreen?.();
    }
  }

  function seekBy(seconds) {
    video.currentTime = Math.max(0, Math.min(video.duration || Infinity, video.currentTime + seconds));
  }

  function setAutoplay(on) {
    settings.autoplay = on;
    saveSettings();
  }

  /** Back to the start, or to the previous video when already near the start. */
  function previous() {
    if (video.currentTime > 3 || !options.onPrevious) {
      video.currentTime = 0;
    } else {
      options.onPrevious();
    }
  }

  // -- Settings menu ---------------------------------------------------------------------------------

  function closeMenu() {
    menu.hidden = true;
    settingsButton.classList.remove('open');
  }

  // Like every popup, the settings close when clicking anywhere else.
  function onOutsideClick(event) {
    if (!menu.hidden && !menu.contains(event.target) && !settingsButton.contains(event.target)) {
      closeMenu();
      closedByClick = event.target === video;
    }
  }
  document.addEventListener('pointerdown', onOutsideClick, true);

  function toggleMenu(page = 'main') {
    if (!menu.hidden && page === 'main') {
      closeMenu();
      return;
    }
    renderMenu(page);
    menu.hidden = false;
    settingsButton.classList.add('open');
  }

  function menuRow(iconName, label, value, onclick) {
    return h('button', { type: 'button', class: 'menu-row', role: 'menuitem', onclick }, icon(iconName), h('span', { class: 'menu-label' }, label), h('span', { class: 'menu-value' }, value, icon('chevronRight')));
  }

  function menuChoices(title, choices) {
    return [
      h('button', { type: 'button', class: 'menu-header', onclick: () => renderMenu('main') }, icon('chevronLeft'), title),
      ...choices.map((choice) =>
        h(
          'button',
          {
            type: 'button',
            class: `menu-choice${choice.selected ? ' selected' : ''}`,
            role: 'menuitemradio',
            'aria-checked': String(Boolean(choice.selected)),
            onclick: () => {
              choice.action();
              closeMenu();
            },
          },
          h('span', { class: 'check' }, choice.selected && icon('check')),
          choice.label,
        ),
      ),
    ];
  }

  function currentQualityLabel() {
    if (saved) {
      return 'Downloaded';
    }
    if (!engine) {
      return '360p';
    }
    const current = engine.videoFormat;
    return quality === 'auto' ? `Auto (${qualityLabel(current.height, current.fps)})` : qualityLabel(current.height, current.fps);
  }

  function renderMenu(page) {
    const speed = video.playbackRate === 1 ? 'Normal' : String(video.playbackRate);
    if (page === 'main') {
      show(
        menu,
        captionTracks.length > 0 && menuRow('subtitles', 'Subtitles/CC', captionTrack ? captionTrack.caption.label : 'Off', () => renderMenu('captions')),
        audios.length > 1 && menuRow('audioTrack', 'Audio track', audio?.language ? languageName(audio.language) : 'Default', () => renderMenu('audio')),
        options.next &&
          h(
            'button',
            {
              type: 'button',
              class: 'menu-row',
              role: 'menuitemcheckbox',
              'aria-checked': String(settings.autoplay),
              onclick: () => {
                setAutoplay(!settings.autoplay);
                renderMenu('main');
              },
            },
            icon('playCircleOutline'),
            h('span', { class: 'menu-label' }, 'Autoplay'),
            h('span', { class: `menu-switch${settings.autoplay ? ' on' : ''}` }),
          ),
        menuRow('speed', 'Playback speed', speed, () => renderMenu('speed')),
        menuRow('quality', 'Quality', currentQualityLabel(), () => renderMenu('quality')),
      );
    } else if (page === 'speed') {
      show(menu, menuChoices('Playback speed', SPEEDS.map((rate) => ({ label: rate === 1 ? 'Normal' : String(rate), selected: video.playbackRate === rate, action: () => { video.playbackRate = rate; } }))));
    } else if (page === 'quality') {
      const choices = engine
        ? [
            ...ladder.map((format) => ({ label: qualityLabel(format.height, format.fps), selected: quality === format.itag, action: () => setQuality(format.itag) })),
            { label: `Auto${quality === 'auto' && engine ? ` (${qualityLabel(engine.videoFormat.height, engine.videoFormat.fps)})` : ''}`, selected: quality === 'auto', action: () => setQuality('auto') },
          ]
        : [{ label: saved ? 'Downloaded' : '360p', selected: true, action: () => {} }];
      show(menu, menuChoices('Quality', choices));
    } else if (page === 'captions') {
      show(menu, menuChoices('Subtitles/CC', [{ label: 'Off', selected: !captionTrack, action: () => setCaption(null) }, ...captionTracks.map((entry) => ({ label: entry.caption.label, selected: captionTrack === entry, action: () => setCaption(entry) }))]));
    } else if (page === 'audio') {
      show(menu, menuChoices('Audio track', audios.map((format) => ({ label: `${format.language ? languageName(format.language) : 'Default'}${format.default ? ' original' : ''}`, selected: audio === format, action: () => setAudio(format) }))));
    }
  }

  // -- Progress bar ------------------------------------------------------------------------------------

  function fraction(event) {
    const box = progress.getBoundingClientRect();
    return Math.min(1, Math.max(0, (event.clientX - box.left) / box.width));
  }

  function updateProgress() {
    const total = video.duration || options.duration || 0;
    const current = video.currentTime;
    if (!scrubbing) {
      played.style.width = `${total ? (current / total) * 100 : 0}%`;
      scrubber.style.left = played.style.width;
    }
    let end = 0;
    for (let index = 0; index < video.buffered.length; index += 1) {
      if (video.buffered.start(index) <= current + 0.5) {
        end = Math.max(end, video.buffered.end(index));
      }
    }
    buffered.style.width = `${total ? (end / total) * 100 : 0}%`;
    time.querySelector('.current').textContent = formatTime(current) ?? '0:00';
    time.querySelector('.total').textContent = formatTime(total) ?? '0:00';
    progress.setAttribute('aria-valuemax', String(Math.floor(total)));
    progress.setAttribute('aria-valuenow', String(Math.floor(current)));
    progress.setAttribute('aria-valuetext', `${formatTime(current)} of ${formatTime(total)}`);
  }

  progress.addEventListener('pointermove', (event) => {
    const total = video.duration || options.duration || 0;
    const at = fraction(event);
    hovered.style.width = `${at * 100}%`;
    tooltip.textContent = formatTime(at * total) ?? '';
    tooltip.hidden = false;
    const box = progress.getBoundingClientRect();
    const half = tooltip.offsetWidth / 2;
    tooltip.style.left = `${Math.min(box.width - half, Math.max(half, at * box.width))}px`;
    if (scrubbing) {
      played.style.width = `${at * 100}%`;
      scrubber.style.left = played.style.width;
    }
  });
  progress.addEventListener('pointerleave', () => {
    if (!scrubbing) {
      tooltip.hidden = true;
      hovered.style.width = '0';
    }
  });
  progress.addEventListener('pointerdown', (event) => {
    scrubbing = true;
    progress.setPointerCapture(event.pointerId);
    element.classList.add('scrubbing');
    played.style.width = `${fraction(event) * 100}%`;
    scrubber.style.left = played.style.width;
  });
  progress.addEventListener('pointerup', (event) => {
    if (!scrubbing) {
      return;
    }
    scrubbing = false;
    element.classList.remove('scrubbing');
    tooltip.hidden = true;
    const total = video.duration || options.duration || 0;
    video.currentTime = fraction(event) * total;
  });

  volumeSlider.addEventListener('input', () => {
    video.volume = Number(volumeSlider.value);
    video.muted = video.volume === 0;
  });

  // -- Showing and hiding the controls -----------------------------------------------------------------

  function wake() {
    element.classList.remove('idle');
    clearTimeout(hideTimer);
    hideTimer = setTimeout(() => {
      if (!video.paused && menu.hidden && !scrubbing) {
        element.classList.add('idle');
      }
    }, HIDE_CONTROLS_MS);
  }
  element.addEventListener('pointermove', wake);
  element.addEventListener('pointerleave', () => {
    if (!video.paused && menu.hidden) {
      element.classList.add('idle');
    }
  });

  video.addEventListener('click', () => {
    // A click that only closed the settings does not also pause.
    if (closedByClick) {
      closedByClick = false;
      return;
    }
    togglePlay();
  });
  video.addEventListener('dblclick', toggleFullscreen);
  document.addEventListener('fullscreenchange', onFullscreen);
  function onFullscreen() {
    const full = document.fullscreenElement === element;
    element.classList.toggle('fullscreen', full);
    fullscreenButton.replaceChildren(icon(full ? 'fullscreenExit' : 'fullscreen'));
    fullscreenButton.setAttribute('aria-label', full ? 'Exit full screen (f)' : 'Full screen (f)');
  }

  // -- Video events ------------------------------------------------------------------------------------

  video.addEventListener('play', () => {
    element.dataset.state = 'playing';
    playButton.replaceChildren(icon('pause'));
    playButton.setAttribute('aria-label', 'Pause (k)');
    wake();
  });
  video.addEventListener('pause', () => {
    element.dataset.state = 'paused';
    playButton.replaceChildren(icon('play'));
    playButton.setAttribute('aria-label', 'Play (k)');
    element.classList.remove('idle');
    report();
  });
  video.addEventListener('waiting', () => {
    spinner.hidden = false;
  });
  for (const name of ['playing', 'canplay', 'seeked']) {
    video.addEventListener(name, () => {
      spinner.hidden = true;
      message.hidden = true;
    });
  }
  video.addEventListener('timeupdate', updateProgress);
  video.addEventListener('progress', updateProgress);
  video.addEventListener('durationchange', updateProgress);
  video.addEventListener('volumechange', updateVolume);
  video.addEventListener('ratechange', () => {
    if (!menu.hidden) {
      renderMenu('main');
    }
  });
  video.addEventListener('error', () => {
    // The DASH engine handles its own errors; this is the file being played.
    if (!engine && !destroyed && video.getAttribute('src')) {
      fail('This video could not be played.');
    }
  });
  video.addEventListener('ended', () => {
    element.dataset.state = 'ended';
    playButton.replaceChildren(icon('replay'));
    playButton.setAttribute('aria-label', 'Replay');
    report();
    if (options.next && settings.autoplay) {
      startCountdown();
    }
  });
  updateVolume();

  function report() {
    if (video.currentTime > 0) {
      options.onProgress?.(video.ended ? video.duration : video.currentTime);
    }
  }
  reportTimer = setInterval(() => {
    if (!video.paused) {
      report();
    }
  }, PROGRESS_REPORT_MS);

  // -- Autoplay next ------------------------------------------------------------------------------------------

  function startCountdown() {
    const next = options.next;
    let left = AUTOPLAY_SECONDS;
    const counter = h('span', {}, String(left));
    show(
      endscreen,
      h(
        'div',
        { class: 'up-next' },
        h('p', { class: 'up-next-label' }, 'Up next in ', counter),
        h('img', { src: next.thumbnail ?? app.thumbnailUrl(next.id), alt: '' }),
        h('p', { class: 'up-next-title' }, next.title),
        next.channel?.name && h('p', { class: 'up-next-channel' }, next.channel.name),
        h(
          'div',
          { class: 'up-next-actions' },
          h('button', { type: 'button', class: 'pill-button', onclick: cancelCountdown }, 'Cancel'),
          h('button', { type: 'button', class: 'pill-button primary', onclick: () => options.onNext?.() }, 'Play now'),
        ),
      ),
    );
    endscreen.hidden = false;
    countdown = setInterval(() => {
      left -= 1;
      counter.textContent = String(left);
      if (left <= 0) {
        cancelCountdown();
        options.onNext?.();
      }
    }, 1000);
  }

  function cancelCountdown() {
    clearInterval(countdown);
    countdown = null;
    endscreen.hidden = true;
  }

  // -- Keyboard -----------------------------------------------------------------------------------------------

  function onKey(event) {
    const target = event.target;
    if (
      event.ctrlKey ||
      event.metaKey ||
      event.altKey ||
      target instanceof HTMLInputElement ||
      target instanceof HTMLTextAreaElement ||
      target?.isContentEditable
    ) {
      return;
    }
    const key = event.key;
    const handled = {
      ' ': () => togglePlay(),
      k: () => togglePlay(),
      j: () => seekBy(-10),
      l: () => seekBy(10),
      ArrowLeft: () => seekBy(-5),
      ArrowRight: () => seekBy(5),
      ArrowUp: () => { video.volume = Math.min(1, video.volume + 0.05); video.muted = false; },
      ArrowDown: () => { video.volume = Math.max(0, video.volume - 0.05); },
      m: () => toggleMute(),
      f: () => toggleFullscreen(),
      t: () => toggleTheater(),
      c: () => toggleCaptions(),
      N: () => options.onNext?.(),
      P: () => previous(),
      '>': () => { video.playbackRate = SPEEDS[Math.min(SPEEDS.length - 1, SPEEDS.indexOf(video.playbackRate) + 1)] ?? 1; },
      '<': () => { video.playbackRate = SPEEDS[Math.max(0, SPEEDS.indexOf(video.playbackRate) - 1)] ?? 1; },
      Home: () => { video.currentTime = 0; },
      End: () => { video.currentTime = video.duration; },
    }[key];
    if (handled) {
      if (key === ' ' && target instanceof HTMLButtonElement && !element.contains(target)) {
        return;
      }
      event.preventDefault();
      handled();
      wake();
    } else if (/^[0-9]$/.test(key) && video.duration) {
      video.currentTime = (Number(key) / 10) * video.duration;
    }
  }
  document.addEventListener('keydown', onKey);

  // -- Media session (keyboard media keys, system controls) -----------------------------------------------------

  if ('mediaSession' in navigator) {
    navigator.mediaSession.metadata = new MediaMetadata({
      title: options.title ?? '',
      artist: options.channel ?? '',
      artwork: options.artwork ? [{ src: new URL(options.artwork, location.href).href }] : [],
    });
    navigator.mediaSession.setActionHandler('nexttrack', options.next ? () => options.onNext?.() : null);
    navigator.mediaSession.setActionHandler('seekbackward', () => seekBy(-10));
    navigator.mediaSession.setActionHandler('seekforward', () => seekBy(10));
  }

  load();

  return {
    element,
    video,
    seek(seconds) {
      video.currentTime = seconds;
      video.play().catch(() => {});
      element.scrollIntoView({ behavior: 'smooth', block: 'center' });
    },
    destroy() {
      destroyed = true;
      report();
      engine?.destroy();
      clearInterval(reportTimer);
      clearInterval(autoTimer);
      clearTimeout(hideTimer);
      cancelCountdown();
      document.removeEventListener('keydown', onKey);
      document.removeEventListener('fullscreenchange', onFullscreen);
      document.removeEventListener('pointerdown', onOutsideClick, true);
      video.pause();
      video.removeAttribute('src');
      video.load();
    },
  };
}
