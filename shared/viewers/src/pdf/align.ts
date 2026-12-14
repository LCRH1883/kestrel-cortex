// Map a DOM text selection on a pdf.js page to code-point offsets in the
// page's *stored* text. pdf.js text-layer strings differ from the stored
// extraction (spacing, line breaks, ligatures), so we search for the selected
// characters in the stored text, ignoring whitespace, and use the stored word
// boxes to choose between repeated occurrences. If that is not decisive we
// say so instead of guessing.

import type { Rect, Word } from "./types";

export type Alignment = { ok: true; start: number; end: number; occurrences: number } | { ok: false; reason: string };

const SKIP = /[\s­​-‍﻿]/u;
const DASHES = /[‐-―−]/gu;

/** Non-space characters of `text` (NFKC) with the code-point offset each came from. */
export function normalizeWithMap(text: string): { chars: string[]; cp: number[] } {
  const chars: string[] = [];
  const cp: number[] = [];
  let i = 0;
  for (const ch of text) {
    for (const c of ch.normalize("NFKC").replace(DASHES, "-")) {
      if (!SKIP.test(c)) {
        chars.push(c);
        cp.push(i);
      }
    }
    i += 1; // for..of walks code points, so i is a code-point offset
  }
  return { chars, cp };
}

/** Code-point length of a JS (UTF-16) string. */
export function cpLength(s: string): number {
  return Array.from(s).length;
}

/** Every [start, end) code-point range in `stored` whose non-space characters equal the selection's. */
export function findOccurrences(stored: string, selected: string): [number, number][] {
  const hay = normalizeWithMap(stored);
  const needle = normalizeWithMap(selected).chars;
  if (needle.length === 0) return [];
  const out: [number, number][] = [];
  const n = hay.chars.length;
  const m = needle.length;
  outer: for (let i = 0; i + m <= n; i++) {
    for (let j = 0; j < m; j++) if (hay.chars[i + j] !== needle[j]) continue outer;
    out.push([hay.cp[i], hay.cp[i + m - 1] + 1]);
  }
  return out;
}

function area(a: Rect, b: Rect): number {
  const w = Math.min(a[2], b[2]) - Math.max(a[0], b[0]);
  const h = Math.min(a[3], b[3]) - Math.max(a[1], b[1]);
  return w > 0 && h > 0 ? w * h : 0;
}

export function wordBoxes(words: Word[], start: number, end: number): Rect[] {
  return words.filter((w) => w[1] > start && w[0] < end).map((w) => [w[2], w[3], w[4], w[5]] as Rect);
}

/** Overlap between the stored word boxes of a range and the selection's normalized rects. */
export function overlapScore(words: Word[], start: number, end: number, selection: Rect[]): number {
  let total = 0;
  for (const box of wordBoxes(words, start, end)) for (const r of selection) total += area(box, r);
  return total;
}

/** A printed paragraph number at the start of a selection: "9.", "10A.", "12)", "(a)", "(iv)", "b." */
const LEADING_LABEL = /^\s*(?:\d{1,3}[A-Za-z]?[.):]|\([0-9A-Za-z]{1,5}\)|[a-z]{1,4}[.)])\s+/;

export function align(stored: string, words: Word[], selected: string, selectionRects: Rect[]): Alignment {
  if (!selected.trim()) return { ok: false, reason: "Nothing selected." };
  let found = findOccurrences(stored, selected);
  if (found.length === 0) {
    // Text extraction often loses list numbering that is drawn on the page, so a selection
    // starting with "9." can still match the stored text without it.
    const bare = selected.replace(LEADING_LABEL, "");
    if (bare !== selected && bare.trim()) found = findOccurrences(stored, bare);
  }
  if (found.length === 0) {
    return {
      ok: false,
      reason:
        "The selected text could not be matched to this page's stored text. Use “Passages on this page” to choose the lines instead.",
    };
  }
  if (found.length === 1) return { ok: true, start: found[0][0], end: found[0][1], occurrences: 1 };
  const scored = found
    .map(([s, e]) => ({ s, e, score: overlapScore(words, s, e, selectionRects) }))
    .sort((a, b) => b.score - a.score);
  const [best, next] = scored;
  if (best.score > 0 && best.score > next.score * 1.5) {
    return { ok: true, start: best.s, end: best.e, occurrences: found.length };
  }
  return {
    ok: false,
    reason: `This text appears ${found.length} times on the page and the selection could not be tied to one of them. Select a longer passage or use “Passages on this page”.`,
  };
}

/** Client rects of a DOM range, normalized to the page element (0..1, top-left). */
export function normalizedRects(range: Range, page: HTMLElement): Rect[] {
  const box = page.getBoundingClientRect();
  if (!box.width || !box.height) return [];
  return Array.from(range.getClientRects())
    .filter((r) => r.width > 0 && r.height > 0)
    .map((r) => [
      (r.left - box.left) / box.width,
      (r.top - box.top) / box.height,
      (r.right - box.left) / box.width,
      (r.bottom - box.top) / box.height,
    ]);
}

/** Lines of stored text with code-point offsets, for the keyboard passage picker. */
export function storedLines(text: string): { start: number; end: number; text: string }[] {
  const lines: { start: number; end: number; text: string }[] = [];
  let pos = 0;
  for (const line of text.split("\n")) {
    const len = cpLength(line);
    if (line.trim()) lines.push({ start: pos, end: pos + len, text: line });
    pos += len + 1;
  }
  return lines;
}

/** Slice by code-point offsets (JS slice is UTF-16). */
export function cpSlice(text: string, start: number, end: number): string {
  return Array.from(text).slice(start, end).join("");
}
