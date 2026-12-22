// Just enough of the WebM (Matroska) format to play YouTube's DASH streams
// with MediaSource: the initialization segment is everything before the Cues,
// and the Cues list where each Cluster (media segment) starts.

const ID = {
  ebml: 0x1a45dfa3,
  segment: 0x18538067,
  info: 0x1549a966,
  timecodeScale: 0x2ad7b1,
  cues: 0x1c53bb6b,
  cluster: 0x1f43b675,
  cuePoint: 0xbb,
  cueTime: 0xb3,
  cueTrackPositions: 0xb7,
  cueClusterPosition: 0xf1,
};

/** Reads an EBML variable-length integer at `offset`: `{value, length}`; null if cut. */
function vint(bytes, offset, { mask = true } = {}) {
  const first = bytes[offset];
  if (first === undefined || first === 0) {
    return null;
  }
  let length = 1;
  while (!(first & (0x80 >> (length - 1)))) {
    length += 1;
  }
  if (offset + length > bytes.length) {
    return null;
  }
  let value = mask ? first & (0xff >> length) : first;
  let unknown = value === (0xff >> length);
  for (let index = 1; index < length; index += 1) {
    value = value * 256 + bytes[offset + index];
    unknown &&= bytes[offset + index] === 0xff;
  }
  return { value: mask && unknown ? Infinity : value, length };
}

/** The element header at `offset`: `{id, dataStart, end}`; null if cut. */
function element(bytes, offset) {
  const id = vint(bytes, offset, { mask: false });
  if (!id) {
    return null;
  }
  const size = vint(bytes, offset + id.length);
  if (!size) {
    return null;
  }
  const dataStart = offset + id.length + size.length;
  return { id: id.value, dataStart, end: dataStart + size.value };
}

function readUint(bytes, start, end) {
  let value = 0;
  for (let index = start; index < end; index += 1) {
    value = value * 256 + bytes[index];
  }
  return value;
}


/**
 * Where the init segment and the Cues are, from the first bytes of a file:
 * `{initEnd, cuesStart, cuesEnd, segmentStart, timescale}`, or `{needed}` when
 * more bytes are needed.
 */
export function locate(bytes) {
  const header = element(bytes, 0);
  if (!header || header.id !== ID.ebml) {
    throw new Error('not a WebM file');
  }
  const segment = element(bytes, header.end);
  if (!segment) {
    return { needed: bytes.length * 2 };
  }
  if (segment.id !== ID.segment) {
    throw new Error('WebM file without a segment');
  }
  let timescale = 1_000_000;
  let offset = segment.dataStart;
  while (offset < bytes.length) {
    const child = element(bytes, offset);
    if (!child) {
      break;
    }
    if (child.id === ID.info && child.end <= bytes.length) {
      for (let at = child.dataStart; at < child.end; ) {
        const field = element(bytes, at);
        if (!field) {
          break;
        }
        if (field.id === ID.timecodeScale) {
          timescale = readUint(bytes, field.dataStart, field.end);
        }
        at = field.end;
      }
    }
    if (child.id === ID.cues) {
      return {
        initEnd: offset,
        cuesStart: offset,
        cuesEnd: child.end,
        segmentStart: segment.dataStart,
        timescale,
      };
    }
    if (child.id === ID.cluster) {
      throw new Error('the stream has no segment index');
    }
    if (!Number.isFinite(child.end)) {
      break;
    }
    offset = child.end;
  }
  return { needed: Math.max(offset + 64 * 1024, bytes.length * 2) };
}

/**
 * Media segments from the Cues (`bytes` starts at the Cues element):
 * `[{start, end, time, duration}]`, byte ranges inclusive (`end` of the last
 * one is `fileSize - 1`, or null when unknown), times in seconds.
 */
export function parseCues(bytes, { segmentStart, timescale }, fileSize, totalDuration) {
  const cues = element(bytes, 0);
  const points = [];
  for (let offset = cues.dataStart; offset < cues.end; ) {
    const point = element(bytes, offset);
    if (!point) {
      break;
    }
    if (point.id === ID.cuePoint) {
      let time = null;
      let position = null;
      for (let at = point.dataStart; at < point.end; ) {
        const field = element(bytes, at);
        if (!field) {
          break;
        }
        if (field.id === ID.cueTime) {
          time = readUint(bytes, field.dataStart, field.end);
        } else if (field.id === ID.cueTrackPositions && position === null) {
          for (let inner = field.dataStart; inner < field.end; ) {
            const item = element(bytes, inner);
            if (!item) {
              break;
            }
            if (item.id === ID.cueClusterPosition) {
              position = readUint(bytes, item.dataStart, item.end);
            }
            inner = item.end;
          }
        }
        at = field.end;
      }
      if (time !== null && position !== null) {
        points.push({ time: (time * timescale) / 1e9, start: segmentStart + position });
      }
    }
    offset = point.end;
  }
  return points.map((point, index) => {
    const next = points[index + 1];
    return {
      start: point.start,
      end: next ? next.start - 1 : fileSize ? fileSize - 1 : null,
      time: point.time,
      duration: (next ? next.time : totalDuration ?? point.time) - point.time,
    };
  });
}

