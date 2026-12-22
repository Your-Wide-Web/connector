// Plays a video from separate MP4 video and audio streams with MediaSource,
// like YouTube does: segments are fetched with range requests as playback
// advances, and the video quality can change without interrupting playback.

import * as mp4 from './mp4.js';
import * as webm from './webm.js';

/** Seconds buffered ahead of the playback position. */
const BUFFER_AHEAD = 30;
/** Seconds kept behind the playback position (for small seeks back). */
const BUFFER_BEHIND = 30;
/** How often buffering is checked, in milliseconds. */
const TICK_MS = 250;
/** Attempts per segment before giving up. */
const ATTEMPTS = 3;

class HttpError extends Error {}

/** Fetches bytes `start` to `end` (inclusive; to the end of the file when null). */
async function fetchRange(url, start, end, signal) {
  const response = await fetch(url, { headers: { Range: `bytes=${start}-${end ?? ''}` }, signal });
  if (!response.ok) {
    throw new HttpError(`stream answered ${response.status}`);
  }
  return new Uint8Array(await response.arrayBuffer());
}

/** Init segment and segment index of a stream, cached per URL. */
const indexes = new Map();

async function probe(url, locate) {
  let bytes = await fetchRange(url, 0, mp4.PROBE_BYTES - 1);
  let found = locate(bytes);
  for (let attempt = 0; found.needed || Math.max(found.initEnd, found.indexEnd) > bytes.length; attempt += 1) {
    if (attempt > 8) {
      throw new Error('the segment index is too far in the stream');
    }
    const wanted = found.needed ?? Math.max(found.initEnd, found.indexEnd);
    bytes = await fetchRange(url, 0, wanted - 1);
    found = locate(bytes);
  }
  return { bytes, found };
}

function loadIndex(url, format, duration) {
  if (!indexes.has(url)) {
    const promise = (async () => {
      if (format.mime.includes('webm')) {
        const { bytes, found } = await probe(url, (data) => {
          const located = webm.locate(data);
          return located.needed ? located : { ...located, indexEnd: located.cuesEnd };
        });
        return {
          init: bytes.slice(0, found.initEnd),
          segments: webm.parseCues(bytes.subarray(found.cuesStart, found.cuesEnd), found, format.size, duration),
        };
      }
      const { bytes, found } = await probe(url, (data) => {
        const located = mp4.locate(data);
        return located.needed ? located : { ...located, indexEnd: located.sidxEnd };
      });
      return {
        init: bytes.slice(0, found.initEnd),
        segments: mp4.parseSidx(bytes.subarray(found.sidxStart, found.sidxEnd), found.sidxStart),
      };
    })();
    promise.catch(() => indexes.delete(url));
    indexes.set(url, promise);
  }
  return indexes.get(url);
}

function waitUpdate(buffer) {
  return buffer.updating
    ? new Promise((resolve) => buffer.addEventListener('updateend', resolve, { once: true }))
    : Promise.resolve();
}

/** End of the buffered range containing `time`, or `time` if it is not buffered. */
function bufferedEnd(buffer, time) {
  const ranges = buffer.buffered;
  for (let index = 0; index < ranges.length; index += 1) {
    if (ranges.start(index) <= time + 0.2 && time < ranges.end(index)) {
      return ranges.end(index);
    }
  }
  return time;
}

class Track {
  constructor(engine, format) {
    this.engine = engine;
    this.format = format;
    this.buffer = null;
    this.index = null;
    this.needsInit = true;
    this.lastIndex = -1;
    this.busy = false;
    this.switching = false;
    this.controller = null;
  }

  async open(source) {
    this.index = await loadIndex(this.engine.urlFor(this.format), this.format, this.engine.duration);
    this.buffer = source.addSourceBuffer(this.format.mime);
  }

  done() {
    return this.index !== null && this.lastIndex >= this.index.segments.length - 1;
  }

  seeked() {
    this.controller?.abort();
    this.lastIndex = -1;
  }

  /** Switch to another format of the same kind, keeping what plays now. */
  async switchTo(format) {
    const index = await loadIndex(this.engine.urlFor(format), format, this.engine.duration);
    this.switching = true;
    try {
      await this.replaceFormat(format, index);
    } finally {
      this.switching = false;
    }
  }

  async replaceFormat(format, index) {
    this.controller?.abort();
    while (this.busy) {
      await new Promise((resolve) => setTimeout(resolve, 20));
    }
    await waitUpdate(this.buffer);
    if (format.mime !== this.format.mime) {
      this.buffer.changeType(format.mime);
    }
    this.format = format;
    this.index = index;
    this.needsInit = true;
    this.lastIndex = -1;
    // Drop what was buffered in the old quality past the next second.
    const from = this.engine.video.currentTime + 1;
    if (this.engine.source.duration > from) {
      this.buffer.remove(from, this.engine.source.duration);
      await waitUpdate(this.buffer);
    }
  }

  async tick() {
    if (
      this.busy ||
      this.switching ||
      !this.index ||
      !this.buffer ||
      this.engine.source.readyState === 'closed'
    ) {
      return;
    }
    const { video } = this.engine;
    const now = video.currentTime;
    const end = bufferedEnd(this.buffer, now);
    if (end - now >= BUFFER_AHEAD) {
      await this.trim(now);
      return;
    }
    const { segments } = this.index;
    let next = mp4.segmentAt(segments, end > now ? end + 0.1 : now);
    if (end > now && next <= this.lastIndex) {
      next = this.lastIndex + 1;
    }
    if (next >= segments.length || (end > now && segments[next].time > end + 1)) {
      return;
    }
    this.busy = true;
    try {
      await this.append(next);
    } finally {
      this.busy = false;
    }
  }

  async append(next) {
    const segment = this.index.segments[next];
    const url = this.engine.urlFor(this.format);
    this.controller = new AbortController();
    let bytes;
    for (let attempt = 1; ; attempt += 1) {
      const started = performance.now();
      try {
        bytes = await fetchRange(url, segment.start, segment.end, this.controller.signal);
        this.engine.measure(bytes.length, performance.now() - started);
        break;
      } catch (error) {
        if (error.name === 'AbortError') {
          return;
        }
        if (attempt >= ATTEMPTS) {
          this.engine.fail(error);
          return;
        }
        await new Promise((resolve) => setTimeout(resolve, 500 * attempt));
      }
    }
    if (this.engine.source.readyState === 'closed') {
      return;
    }
    await waitUpdate(this.buffer);
    try {
      if (this.needsInit) {
        this.buffer.appendBuffer(this.index.init);
        await waitUpdate(this.buffer);
        this.needsInit = false;
      }
      this.buffer.appendBuffer(bytes);
      await waitUpdate(this.buffer);
      this.lastIndex = next;
    } catch (error) {
      if (error.name === 'QuotaExceededError') {
        await this.trim(this.engine.video.currentTime, 5);
        return;
      }
      throw error;
    }
    this.engine.maybeEnd();
  }

  async trim(now, keep = BUFFER_BEHIND) {
    const ranges = this.buffer.buffered;
    if (ranges.length && ranges.start(0) < now - keep && !this.buffer.updating) {
      this.buffer.remove(0, now - keep);
      await waitUpdate(this.buffer);
    }
  }
}

/**
 * Plays `video` (a `<video>` element) from a video format and an audio format.
 * `urlFor(format)` is the URL serving a format with range requests.
 */
export class DashEngine {
  constructor(video, { urlFor, duration, videoFormat, audioFormat, onError }) {
    this.video = video;
    this.urlFor = urlFor;
    this.duration = duration;
    this.onError = onError;
    this.source = new MediaSource();
    this.tracks = [new Track(this, videoFormat), new Track(this, audioFormat)];
    this.bandwidth = null;
    this.timer = null;
    this.ended = false;
    this.onSeeking = () => {
      this.ended = false;
      for (const track of this.tracks) {
        track.seeked();
      }
      this.tick();
    };
    this.objectUrl = URL.createObjectURL(this.source);
  }

  get videoFormat() {
    return this.tracks[0].format;
  }

  /** Attach to the video element and start buffering at `time`. */
  async start(time = 0) {
    const opened = new Promise((resolve) =>
      this.source.addEventListener('sourceopen', resolve, { once: true }),
    );
    this.video.src = this.objectUrl;
    await opened;
    URL.revokeObjectURL(this.objectUrl);
    if (this.duration) {
      this.source.duration = this.duration;
    }
    await Promise.all(this.tracks.map((track) => track.open(this.source)));
    if (time > 0) {
      this.video.currentTime = time;
    }
    this.video.addEventListener('seeking', this.onSeeking);
    this.timer = setInterval(() => this.tick(), TICK_MS);
    this.tick();
  }

  /** Change the video quality. */
  async setVideoFormat(format) {
    if (format.itag === this.videoFormat.itag) {
      return;
    }
    await this.tracks[0].switchTo(format);
    this.ended = false;
    this.tick();
  }

  tick() {
    for (const track of this.tracks) {
      track.tick().catch((error) => this.fail(error));
    }
  }

  measure(bytes, milliseconds) {
    if (bytes < 64 * 1024 || milliseconds <= 0) {
      return;
    }
    const sample = (bytes * 8 * 1000) / milliseconds;
    this.bandwidth = this.bandwidth === null ? sample : 0.7 * this.bandwidth + 0.3 * sample;
  }

  maybeEnd() {
    if (
      !this.ended &&
      this.tracks.every((track) => track.done() && !track.buffer.updating) &&
      this.source.readyState === 'open'
    ) {
      this.ended = true;
      this.source.endOfStream();
    }
  }

  fail(error) {
    this.destroy();
    this.onError?.(error);
  }

  destroy() {
    clearInterval(this.timer);
    this.video.removeEventListener('seeking', this.onSeeking);
    for (const track of this.tracks) {
      track.controller?.abort();
    }
    if (this.source.readyState === 'open') {
      try {
        this.source.endOfStream();
      } catch {
        // Already ending.
      }
    }
  }
}

/** Whether this browser can play a format with MediaSource. */
export function canPlay(format) {
  return typeof MediaSource !== 'undefined' && MediaSource.isTypeSupported(format.mime);
}
