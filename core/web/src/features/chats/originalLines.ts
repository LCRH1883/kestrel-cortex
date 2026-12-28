// /original uses one-based, inclusive line numbers. Keep the request bounded
// even for a single message that spans several pages of the export.
const MAX_LINES = 400;
const CONTEXT = 4;
const STEP = 20;

interface Window {
  from: number;
  to: number;
  focus: number;
}

export function atMessage(first: number, last: number): Window {
  const from = Math.max(1, first - CONTEXT);
  return { from, to: Math.min(last + CONTEXT, from + MAX_LINES - 1), focus: first };
}

/** Expand by a few lines at first. Once full, turn a page with some overlap
 * and bring the nearest newly revealed line into view. */
export function moveLines(current: Window, count: number, direction: "earlier" | "later"): Window {
  const from = current.from;
  const to = Math.min(current.to, count);
  const room = MAX_LINES - (to - from + 1);
  const step = room > 0 ? Math.min(room, STEP) : MAX_LINES - STEP;
  if (direction === "earlier") {
    if (from <= 1) return current;
    const start = Math.max(1, from - step);
    return { from: start, to: Math.min(to, start + MAX_LINES - 1), focus: from - 1 };
  }
  if (to >= count) return current;
  const end = Math.min(count, to + step);
  return { from: Math.max(from, end - MAX_LINES + 1), to: end, focus: to + 1 };
}
