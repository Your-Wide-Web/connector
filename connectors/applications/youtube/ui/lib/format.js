// Formatting of times and counts for display, as YouTube shows them.

/** `213` → `3:33`, `3725` → `1:02:05`; null when not a number. */
export function duration(seconds) {
  if (typeof seconds !== 'number' || !Number.isFinite(seconds) || seconds < 0) {
    return null;
  }
  const total = Math.floor(seconds);
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = String(total % 60).padStart(2, '0');
  return h > 0 ? `${h}:${String(m).padStart(2, '0')}:${s}` : `${m}:${s}`;
}

/** `1234567` → `1.2M`. */
export function compact(count) {
  if (typeof count !== 'number' || !Number.isFinite(count)) {
    return null;
  }
  return new Intl.NumberFormat('en', { notation: 'compact', maximumFractionDigits: 1 }).format(
    count,
  );
}

/** Bytes as `1.2 GB`. */
export function bytes(size) {
  if (typeof size !== 'number' || !Number.isFinite(size)) {
    return null;
  }
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  let value = size;
  let unit = 0;
  while (value >= 1000 && unit < units.length - 1) {
    value /= 1000;
    unit += 1;
  }
  return `${value.toFixed(value < 10 && unit > 0 ? 1 : 0)} ${units[unit]}`;
}

/** Milliseconds since the epoch as `3 days ago`. */
export function ago(milliseconds) {
  if (typeof milliseconds !== 'number') {
    return null;
  }
  const seconds = Math.max(0, (Date.now() - milliseconds) / 1000);
  const units = [
    ['year', 31536000],
    ['month', 2592000],
    ['week', 604800],
    ['day', 86400],
    ['hour', 3600],
    ['minute', 60],
  ];
  for (const [unit, size] of units) {
    if (seconds >= size) {
      const count = Math.floor(seconds / size);
      return `${count} ${unit}${count > 1 ? 's' : ''} ago`;
    }
  }
  return 'just now';
}

/** `"7h ago"` → `"7 hours ago"`, as YouTube spells relative dates on the watch page. */
export function longAgo(text) {
  const match = /^(\d+)(mo|[smhdwy]) ago$/.exec(text ?? '');
  if (!match) {
    return text;
  }
  const names = { s: 'second', m: 'minute', h: 'hour', d: 'day', w: 'week', mo: 'month', y: 'year' };
  const count = Number(match[1]);
  return `${count} ${names[match[2]]}${count > 1 ? 's' : ''} ago`;
}
