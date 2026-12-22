// Just enough of the MP4 format to play YouTube's DASH streams with MediaSource:
// find the initialization segment (ftyp + moov) and the segment index (sidx),
// which lists every media segment's byte range and duration.

/** Bytes fetched first; YouTube's init segment and index fit in it for most videos. */
export const PROBE_BYTES = 64 * 1024;

/**
 * Top-level boxes in `bytes` (a prefix of the file): `{type, start, end}`.
 * The last one may end past `bytes.length` when the prefix cuts it.
 */
export function topLevelBoxes(bytes) {
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const boxes = [];
  let offset = 0;
  while (offset + 8 <= bytes.length) {
    let size = view.getUint32(offset);
    const type = String.fromCharCode(...bytes.subarray(offset + 4, offset + 8));
    let header = 8;
    if (size === 1) {
      if (offset + 16 > bytes.length) {
        break;
      }
      size = Number(view.getBigUint64(offset + 8));
      header = 16;
    } else if (size === 0) {
      size = Infinity; // Extends to the end of the file.
    }
    if (size < header) {
      throw new Error(`corrupt MP4 box ${type}`);
    }
    boxes.push({ type, start: offset, end: offset + size });
    if (!Number.isFinite(size)) {
      break;
    }
    offset += size;
  }
  return boxes;
}

/**
 * Where the init segment and the index are, from the first bytes of a file:
 * `{initEnd, sidxStart, sidxEnd}`, or null when `bytes` is too short to tell
 * (then fetch up to `needed` bytes and ask again).
 */
export function locate(bytes) {
  const boxes = topLevelBoxes(bytes);
  const moov = boxes.find((box) => box.type === 'moov');
  const sidx = boxes.find((box) => box.type === 'sidx');
  if (moov && sidx) {
    return { initEnd: moov.end, sidxStart: sidx.start, sidxEnd: sidx.end };
  }
  const last = boxes.at(-1);
  if (!last || boxes.some((box) => box.type === 'moof' || box.type === 'mdat')) {
    throw new Error('the stream has no segment index');
  }
  return { needed: Number.isFinite(last.end) ? last.end + 8 * 1024 : bytes.length * 2 };
}

/**
 * Media segments from a sidx box (`bytes` starts at the box, `fileOffset` is
 * where the box starts in the file): `[{start, end, time, duration}]`, byte
 * ranges inclusive, times in seconds.
 */
export function parseSidx(bytes, fileOffset) {
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const boxSize = view.getUint32(0);
  const version = view.getUint8(8);
  let offset = 12 + 4; // Box header, version and flags, reference_ID.
  const timescale = view.getUint32(offset);
  offset += 4;
  let time;
  let firstOffset;
  if (version === 0) {
    time = view.getUint32(offset);
    firstOffset = view.getUint32(offset + 4);
    offset += 8;
  } else {
    time = Number(view.getBigUint64(offset));
    firstOffset = Number(view.getBigUint64(offset + 8));
    offset += 16;
  }
  offset += 2; // reserved
  const count = view.getUint16(offset);
  offset += 2;
  const segments = [];
  let start = fileOffset + boxSize + firstOffset;
  for (let index = 0; index < count; index += 1) {
    const reference = view.getUint32(offset);
    const duration = view.getUint32(offset + 4);
    offset += 12;
    if (reference & 0x80000000) {
      throw new Error('nested segment indexes are not supported');
    }
    const size = reference & 0x7fffffff;
    segments.push({
      start,
      end: start + size - 1,
      time: time / timescale,
      duration: duration / timescale,
    });
    start += size;
    time += duration;
  }
  return segments;
}

/** Index of the segment containing `time` (the last one past the end). */
export function segmentAt(segments, time) {
  let low = 0;
  let high = segments.length - 1;
  while (low < high) {
    const middle = Math.ceil((low + high) / 2);
    if (segments[middle].time <= time + 1e-3) {
      low = middle;
    } else {
      high = middle - 1;
    }
  }
  return low;
}
