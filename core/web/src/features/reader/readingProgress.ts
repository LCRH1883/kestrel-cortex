/** Pure helpers for reading progress and bookmarks (see useReadingProgress.ts and ReaderBookmarks.tsx). */

/** A page counts as seen after it has been on screen this long. */
export const DWELL_MS = 1000;

/**
 * Tracks which pages have stayed on screen for DWELL_MS. `show` when the page changes, `tick` on a timer, and
 * `take` the pages to send. Times are passed in, so the logic is testable without timers.
 */
export class PageSeenTracker {
  private current: number | null = null;
  private since = 0;
  private counted = false;
  private readonly known = new Set<number>();
  private pending = new Set<number>();
  lastPage: number | null = null;

  constructor(alreadySeen: Iterable<number> = []) {
    for (const p of alreadySeen) this.known.add(p);
  }

  /** The page now on screen (null = nothing shown, e.g. the window is hidden). */
  show(page: number | null, now: number) {
    this.tick(now);
    if (page === this.current) return;
    this.current = page;
    this.since = now;
    this.counted = false;
  }

  tick(now: number) {
    if (this.current == null || this.counted || now - this.since < DWELL_MS) return;
    this.counted = true;
    this.lastPage = this.current;
    if (!this.known.has(this.current)) {
      this.known.add(this.current);
      this.pending.add(this.current);
    }
  }

  /** Pages seen since the last call, sorted; empty when there is nothing new to send. */
  take(): number[] {
    const out = [...this.pending].sort((a, b) => a - b);
    this.pending = new Set();
    return out;
  }

  /** Put pages back after a failed send. */
  giveBack(pages: number[]) {
    for (const p of pages) this.pending.add(p);
  }

  /** Merge pages the server already knows (e.g. read on another device). */
  learn(pages: Iterable<number>) {
    for (const p of pages) this.known.add(p);
  }
}

/** "75% read", or "" when the page count is unknown. */
export function reviewedText(percent: number | null | undefined): string {
  return percent == null ? "" : `${percent}% read`;
}

export interface BookmarkLike {
  id: number;
  parent: number | null;
  title: string;
  page: number;
  position: number;
}

export interface TreeRow<T> {
  item: T;
  depth: number;
}

/** Bookmarks in reading order with their depth (1 = top level); orphans of a deleted parent go to the top. */
export function bookmarkRows<T extends BookmarkLike>(items: T[]): TreeRow<T>[] {
  const ids = new Set(items.map((b) => b.id));
  const kids = new Map<number | null, T[]>();
  for (const b of items) {
    const parent = b.parent != null && ids.has(b.parent) ? b.parent : null;
    kids.set(parent, [...(kids.get(parent) ?? []), b]);
  }
  const order = (a: T, b: T) => a.position - b.position || a.page - b.page || a.id - b.id;
  const out: TreeRow<T>[] = [];
  const walk = (parent: number | null, depth: number) => {
    for (const b of (kids.get(parent) ?? []).sort(order)) {
      out.push({ item: b, depth });
      walk(b.id, depth + 1);
    }
  };
  walk(null, 1);
  return out;
}

export const MAX_BOOKMARK_DEPTH = 3;

/** Whether a new bookmark may go inside this one. */
export function canNestUnder(rows: TreeRow<BookmarkLike>[], id: number): boolean {
  const row = rows.find((r) => r.item.id === id);
  return !!row && row.depth < MAX_BOOKMARK_DEPTH;
}

/** One entry of a PDF's own outline, with its page resolved (null when the target could not be found). */
export interface OutlineEntry {
  title: string;
  page: number | null;
  children: OutlineEntry[];
}

/** The outline flattened for a list, with depth; deep levels are kept but indented no further than 4. */
export function outlineRows(entries: OutlineEntry[], depth = 1): TreeRow<OutlineEntry>[] {
  return entries.flatMap((e) => [{ item: e, depth: Math.min(depth, 4) }, ...outlineRows(e.children, depth + 1)]);
}
