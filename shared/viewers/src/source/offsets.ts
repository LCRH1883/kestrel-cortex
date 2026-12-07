// Offsets between the browser and the server.
//
// The server stores zero-based, half-open Unicode *code-point* offsets. JS
// strings and DOM Range offsets count UTF-16 code units, where an emoji (or
// any astral character) takes two. Every conversion is explicit here.

import { normalizeWithMap } from "../pdf/align";

/** Code-point offset -> UTF-16 offset in `text`. */
export function cpToUtf16(text: string, cp: number): number {
  let units = 0;
  let i = 0;
  for (const ch of text) {
    if (i === cp) return units;
    units += ch.length; // 2 for astral characters
    i += 1;
  }
  return units;
}

/** UTF-16 offset -> code-point offset; null when the offset splits a surrogate pair. */
export function utf16ToCp(text: string, units: number): number | null {
  let u = 0;
  let i = 0;
  for (const ch of text) {
    if (u === units) return i;
    u += ch.length;
    if (u > units) return null;
    i += 1;
  }
  return u === units ? i : null;
}

/** UTF-16 offset of (node, offset) from the start of `root`'s text. */
export function utf16OffsetIn(root: Node, node: Node, offset: number): number {
  const r = document.createRange();
  r.setStart(root, 0);
  r.setEnd(node, offset);
  return r.toString().length;
}

/** Split `text` into runs at code-point boundaries, for drawing highlight spans. */
export function cpSegments(
  text: string,
  marks: { start: number; end: number; cls: string; title?: string }[],
): { text: string; cls: string[]; titles: string[] }[] {
  const cps = Array.from(text);
  const cuts = new Set<number>([0, cps.length]);
  for (const m of marks) {
    cuts.add(Math.max(0, Math.min(cps.length, m.start)));
    cuts.add(Math.max(0, Math.min(cps.length, m.end)));
  }
  const points = [...cuts].sort((a, b) => a - b);
  const out: { text: string; cls: string[]; titles: string[] }[] = [];
  for (let i = 0; i + 1 < points.length; i++) {
    const [a, b] = [points[i], points[i + 1]];
    if (a === b) continue;
    const on = marks.filter((m) => m.start <= a && m.end >= b);
    out.push({
      text: cps.slice(a, b).join(""),
      cls: on.map((m) => m.cls),
      titles: on.map((m) => m.title ?? "").filter(Boolean),
    });
  }
  return out;
}

/**
 * Map a rendered-text prefix to a code-point offset in stored text by counting
 * non-space characters (rendered Markdown differs from stored text only in
 * whitespace). Returns null if the rendered characters do not match.
 */
export function storedOffsetFromRendered(stored: string, renderedPrefix: string, atEnd: boolean): number | null {
  const map = normalizeWithMap(stored);
  const k = normalizeWithMap(renderedPrefix).chars.length;
  if (k > map.chars.length) return null;
  if (atEnd) return k === 0 ? 0 : map.cp[k - 1] + 1;
  return k === map.chars.length ? Array.from(stored).length : map.cp[k];
}

/** Do the non-space characters of `rendered` equal stored[start:end)'s? */
export function sameText(stored: string, start: number, end: number, rendered: string): boolean {
  const a = normalizeWithMap(Array.from(stored).slice(start, end).join("")).chars.join("");
  const b = normalizeWithMap(rendered).chars.join("");
  return a === b && a.length > 0;
}
