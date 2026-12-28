/**
 * Pure logic for the transcript reader: page:line references, who is speaking on each line, the speaker filter,
 * Find, and which excerpt bars sit beside a line. No React, so node --test can run it.
 */

/** [page, line, speaker, text] as the server sends them. */
export type LineRow = [number, number, string, string];
export type Ref = [number, number];

export interface ExcerptSpan {
  id: number;
  from: Ref;
  to: Ref;
  side: "ours" | "theirs";
}

const RANGE = /^\s*(\d{1,5})\s*:\s*(\d{1,2})\s*(?:[-–—]\s*(?:(\d{1,5})\s*:\s*)?(\d{1,2})\s*)?$/;

/** "45:12–46:3" → [[45, 12], [46, 3]]; "45:12" and "45:12-16" also work. Null when it is not a reference. */
export function parseRange(value: string): [Ref, Ref] | null {
  const m = RANGE.exec(value ?? "");
  if (!m) return null;
  const a: Ref = [Number(m[1]), Number(m[2])];
  if (m[4] === undefined) return [a, a];
  const b: Ref = [m[3] ? Number(m[3]) : a[0], Number(m[4])];
  return compare(b, a) >= 0 ? [a, b] : null;
}

export function compare(a: Ref, b: Ref): number {
  return a[0] - b[0] || a[1] - b[1];
}

export function rangeLabel(a: Ref, b: Ref): string {
  return compare(a, b) === 0 ? `${a[0]}:${a[1]}` : `${a[0]}:${a[1]}–${b[0]}:${b[1]}`;
}

export function refKey(r: Ref): string {
  return `${r[0]}:${r[1]}`;
}

/** Index of the first line at or after a reference, or -1 when the transcript ends before it. */
export function indexOf(lines: LineRow[], ref: Ref): number {
  let lo = 0;
  let hi = lines.length;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (compare([lines[mid][0], lines[mid][1]], ref) < 0) lo = mid + 1;
    else hi = mid;
  }
  return lo < lines.length ? lo : -1;
}

/** The speaker of every line: a line without a marker continues the turn above it. */
export function turnSpeakers(lines: LineRow[]): string[] {
  let current = "";
  return lines.map(([, , speaker]) => {
    if (speaker) current = speaker;
    return current;
  });
}

/** Speakers in order of first appearance, with how many lines each speaks. */
export function speakerCounts(lines: LineRow[]): { speaker: string; count: number }[] {
  const counts = new Map<string, number>();
  for (const s of turnSpeakers(lines)) if (s) counts.set(s, (counts.get(s) ?? 0) + 1);
  return [...counts].map(([speaker, count]) => ({ speaker, count }));
}

/** Plain words for a speaker marker. */
export function speakerWord(speaker: string): string {
  if (speaker === "Q") return "Questions (Q)";
  if (speaker === "A") return "Answers (A)";
  return speaker.replace(/\b([A-Z])([A-Z'-]+)/g, (_, a: string, b: string) => a + b.toLowerCase());
}

/** Indexes of lines that contain every word of the query (case-insensitive). */
export function find(lines: LineRow[], query: string): number[] {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  if (!words.length) return [];
  const out: number[] = [];
  lines.forEach((row, i) => {
    const text = row[3].toLowerCase();
    if (words.every((w) => text.includes(w))) out.push(i);
  });
  return out;
}

/** For each line, the excerpts that cover it (ours first). */
export function barsByLine(lines: LineRow[], spans: ExcerptSpan[]): Map<number, ExcerptSpan[]> {
  const out = new Map<number, ExcerptSpan[]>();
  const sorted = [...spans].sort((x, y) => (x.side === y.side ? 0 : x.side === "ours" ? -1 : 1));
  for (const span of sorted) {
    const start = indexOf(lines, span.from);
    if (start < 0) continue;
    for (let i = start; i < lines.length && compare([lines[i][0], lines[i][1]], span.to) <= 0; i++) {
      const list = out.get(i) ?? [];
      list.push(span);
      out.set(i, list);
    }
  }
  return out;
}

/** The selection between two clicked lines, in reading order. */
export function selection(lines: LineRow[], a: number, b: number): [Ref, Ref] | null {
  if (a < 0 || b < 0 || a >= lines.length || b >= lines.length) return null;
  const [i, j] = a <= b ? [a, b] : [b, a];
  return [[lines[i][0], lines[i][1]], [lines[j][0], lines[j][1]]];
}

/** "TR-0003 45:12–46:3" */
export function cite(label: string, a: Ref, b: Ref): string {
  return `${label} ${rangeLabel(a, b)}`;
}
