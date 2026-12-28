// Timed words of an audio or video transcript, for marking the word being spoken and seeking by word.

/** [start s, end s, text, [[start s, end s, word], ...]] as the server stores a transcript segment. */
export type StoredSegment = [number, number, string, ([number, number, string][] | undefined)?];

export interface TimedWord {
  start: number;
  end: number;
  text: string;
  /** Index of the segment the word is in. */
  segment: number;
  /** Index of the word in its segment (how a correction names it). */
  word: number;
  /** What the model heard, when the text shown is a person's correction. */
  heard?: string;
}

/** Corrections to words, as the server keeps them: {"<segment>:<word>": "text"}. */
export type WordEdits = Record<string, string>;

/**
 * Every word with its time. Words the engine timed keep their times; a segment without word timings is split on
 * spaces and its time shared out by the length of each word, so every word can still be marked and clicked.
 */
export function timedWords(segments: StoredSegment[], edits: WordEdits = {}): TimedWord[] {
  const out: TimedWord[] = [];
  const push = (start: number, end: number, heard: string, segment: number, word: number) => {
    const fixed = edits[`${segment}:${word}`];
    out.push(fixed !== undefined && fixed !== heard
      ? { start, end, text: fixed, segment, word, heard }
      : { start, end, text: heard, segment, word });
  };
  segments.forEach(([start, end, text, words], segment) => {
    if (words && words.length) {
      words.forEach(([s, e, w], i) => push(s, e, w, segment, i));
      return;
    }
    const parts = text.split(/\s+/).filter(Boolean);
    const total = parts.reduce((n, p) => n + p.length, 0) || 1;
    let at = start;
    parts.forEach((p, i) => {
      const length = ((end - start) * p.length) / total;
      push(at, at + length, p, segment, i);
      at += length;
    });
  });
  return out;
}

/** One spoken line: its time, and its words as places in the word list (`to` is not included). */
export interface SpokenLine {
  start: number;
  end: number;
  from: number;
  to: number;
}

export function spokenLines(words: TimedWord[]): SpokenLine[] {
  const out: SpokenLine[] = [];
  words.forEach((w, i) => {
    const line = out[out.length - 1];
    if (line && words[i - 1].segment === w.segment) {
      line.to = i + 1;
      line.end = Math.max(line.end, w.end);
    } else out.push({ start: w.start, end: w.end, from: i, to: i + 1 });
  });
  return out;
}

/** Index of the word being spoken at `t` seconds, or -1 between words and before the first. */
export function wordAt(words: TimedWord[], t: number): number {
  let lo = 0;
  let hi = words.length - 1;
  let found = -1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (words[mid].start <= t) {
      found = mid;
      lo = mid + 1;
    } else hi = mid - 1;
  }
  return found >= 0 && t < words[found].end ? found : -1;
}

/** 0:06.0, 12:34.5, 1:02:03.0 — the same labels the server gives a cited range. */
export function clock(seconds: number): string {
  const tenths = Math.round(Math.max(0, seconds) * 10);
  const whole = Math.floor(tenths / 10);
  const h = Math.floor(whole / 3600);
  const m = Math.floor((whole % 3600) / 60);
  const s = whole % 60;
  const tail = `${String(s).padStart(2, "0")}.${tenths % 10}`;
  return h ? `${h}:${String(m).padStart(2, "0")}:${tail}` : `${m}:${tail}`;
}

export function rangeLabel(start: number, end: number): string {
  return `${clock(start)}–${clock(end)}`;
}

/** The words heard in a range, for the selection preview. */
export function wordsIn(words: TimedWord[], start: number, end: number): string {
  return words.filter((w) => w.end > start && w.start < end).map((w) => w.text).join(" ");
}

/** A time range anchor's [start, end] in seconds, or null for any other anchor. */
export function mediaSpan(locator: unknown): [number, number] | null {
  const l = locator as { kind?: string; start_s?: number; end_s?: number } | null | undefined;
  return l?.kind === "media" && typeof l.start_s === "number" && typeof l.end_s === "number" ? [l.start_s, l.end_s] : null;
}
