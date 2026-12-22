// State shared by the views: saved (downloaded) videos, save jobs, subscriptions.

import { app, savedVideos } from './api.js';

/** How often save jobs are checked while some are running, in milliseconds. */
const JOBS_POLL_MS = 1000;
/** How long to wait for Sediment to ingest a finished save, in milliseconds. */
const INGEST_WAIT_MS = 60_000;

const listeners = new Set();
let saved = [];
let jobs = [];
let subscriptions = [];
let polling = null;

function emit() {
  for (const listener of listeners) {
    listener();
  }
}

/** Call `listener` whenever saved videos, jobs or subscriptions change. Returns an unsubscribe. */
export function onChange(listener) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export const store = {
  get saved() {
    return saved;
  },
  get jobs() {
    return jobs;
  },
  get subscriptions() {
    return subscriptions;
  },
  savedVideo(id) {
    return saved.find((video) => video.id === id) ?? null;
  },
  job(id) {
    return jobs.find((job) => job.video === id) ?? null;
  },
  isSubscribed(channelId) {
    return subscriptions.some((channel) => channel.id === channelId);
  },
};

export async function refreshSaved() {
  try {
    saved = await savedVideos();
    emit();
  } catch {
    // Sediment unreachable: keep what we have.
  }
}

export async function refreshSubscriptions() {
  try {
    subscriptions = (await app.subscriptions()).channels;
    emit();
  } catch {
    // The app may be down: keep what we have.
  }
}

/**
 * Start saving a video for offline viewing (with its card, for the Downloads
 * page), and follow the job until it is in the library.
 */
export async function save(id, video = null) {
  await app.save(id, video);
  await pollJobs();
}

async function pollJobs() {
  try {
    jobs = (await app.jobs()).jobs;
  } catch {
    return;
  }
  emit();
  const active = jobs.some((job) => job.state === 'queued' || job.state === 'running');
  const finished = jobs.filter((job) => job.state === 'done' && !store.savedVideo(job.video));
  if (finished.length) {
    await waitForIngest(finished.map((job) => job.video));
  }
  clearTimeout(polling);
  polling = active ? setTimeout(pollJobs, JOBS_POLL_MS) : null;
}

async function waitForIngest(ids) {
  const deadline = Date.now() + INGEST_WAIT_MS;
  while (Date.now() < deadline) {
    await refreshSaved();
    if (ids.every((id) => store.savedVideo(id))) {
      return;
    }
    await new Promise((resolve) => setTimeout(resolve, JOBS_POLL_MS));
  }
}

export async function setSubscribed(channel, subscribed) {
  if (subscribed) {
    await app.subscribe(channel);
  } else {
    await app.unsubscribe(channel.id);
  }
  await refreshSubscriptions();
}

/** Load everything once at start. */
export function startStore() {
  refreshSaved();
  refreshSubscriptions();
  pollJobs();
}
