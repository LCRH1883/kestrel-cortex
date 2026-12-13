/**
 * Dragging in the time gutter to choose a time slice: from where the pointer is to the times it means. Pure: no
 * React and no runtime imports, so it runs under `node --test`.
 *
 * The press is remembered as the TIMES of the row it landed on, not as a position: rows are virtualised, so the row
 * pressed may be scrolled away (and taken off the page) before the pointer is released.
 */

/** One row as laid out: top and bottom in the scrolled content (px), and the first and last instant of its messages
 * (epoch ms); null times for a day or silence divider, which has no time of its own. */
export interface RowSpan {
  start: number;
  end: number;
  first: number | null;
  last: number | null;
}

/** The instants of one message row. */
export interface RowTimes {
  first: number;
  last: number;
}

/** A slice as effective instants (epoch ms), start ≤ end. */
export interface DragRange {
  start: number;
  end: number;
}

/** The server keeps an excerpt of at most 31 days (`services/excerpts.py` MAX_SPAN). */
export const MAX_SLICE_DAYS = 31;
export const MAX_SLICE_MS = MAX_SLICE_DAYS * 86_400_000;
/** A press that moves less than this is a click, not a drag. */
export const DRAG_START_PX = 4;

const timed = (s: RowSpan | undefined): RowTimes | null =>
  s && s.first != null && s.last != null ? { first: s.first, last: s.last } : null;

/**
 * The message row at height `y` of the content. `spans` are the rows on the page now, top to bottom. Above the
 * first or below the last, the nearest row. On a divider, the nearest message row in the direction of the drag
 * (`toward`: 1 = down, -1 = up) and, when there is none that way, the other way. Null when no row has a time.
 */
export function rowTimesAt(spans: RowSpan[], y: number, toward: 1 | -1 = 1): RowTimes | null {
  if (!spans.length) return null;
  let i = spans.findIndex((s) => y < s.end);
  if (i < 0) i = spans.length - 1;
  if (timed(spans[i])) return timed(spans[i]);
  // A divider belongs to neither side: a drag going down has not reached the row below it yet, so it ends on the
  // row above; a drag going up ends on the row below.
  for (const step of [-toward, toward]) {
    for (let j = i + step; j >= 0 && j < spans.length; j += step) {
      const found = timed(spans[j]);
      if (found) return found;
    }
  }
  return null;
}

/** The slice from the row pressed to the row the pointer is on now, whichever way the drag went. */
export function dragRange(anchor: RowTimes, current: RowTimes): DragRange {
  return { start: Math.min(anchor.first, current.first), end: Math.max(anchor.last, current.last) };
}

export const tooLong = (r: DragRange) => r.end - r.start > MAX_SLICE_MS;

/** Why a slice this long can't be kept, in words; "" when it can. */
export function limitWords(r: DragRange): string {
  if (!tooLong(r)) return "";
  const days = Math.ceil((r.end - r.start) / 86_400_000);
  return `This is ${days} days. An excerpt holds at most ${MAX_SLICE_DAYS} days: choose a shorter slice.`;
}

/**
 * How far to scroll this frame (px; negative = up) when the pointer is near the top or bottom edge of the scrolled
 * area: faster the closer to (or further past) the edge, never more than `max`. 0 away from the edges.
 */
export function edgeScroll(y: number, top: number, bottom: number, zone = 48, max = 28): number {
  if (bottom - top < zone * 2) return 0;
  const speed = (depth: number) => Math.ceil(max * Math.min(1, depth / zone));
  if (y < top + zone) return -speed(top + zone - y);
  if (y > bottom - zone) return speed(y - (bottom - zone));
  return 0;
}
