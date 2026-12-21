// Formatting of durations and counts for display.

/** `213` → `3:33`, `3725` → `1:02:05`. */
export function duration(seconds) {
  if (typeof seconds !== 'number' || !Number.isFinite(seconds)) {
    return null;
  }
  const total = Math.round(seconds);
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = String(total % 60).padStart(2, '0');
  return h > 0 ? `${h}:${String(m).padStart(2, '0')}:${s}` : `${m}:${s}`;
}

/** `1234567` → `1.2M views`. */
export function views(count) {
  if (typeof count !== 'number') {
    return null;
  }
  const short = new Intl.NumberFormat('en', { notation: 'compact' }).format(count);
  return `${short} views`;
}
