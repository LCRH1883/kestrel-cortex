import type { Rect, Word } from "@caseorg/viewers/pdf/types";

export type Rereads = Record<number, { source: string; text: string }[]>;

interface ReadingLine {
  start: number;
  end: number;
  polygon: [number, number][];
  original?: string;
  reviewed_from?: string;
}

export interface Reading {
  alternatives?: Record<number, string>;
  words?: Word[] | null;
  page_level?: boolean;
  text: string;
  lines?: ReadingLine[];
}

const numeric = /\p{N}/u;
const qualifier = /^(?:[+−–—%‰().,/:\p{Sc}-]+|USD|CAD|KRW|EUR|GBP|JPY|CNY|AUD|HKD|원|달러|년|월|일|Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\.?$/iu;

// Keep these units aligned with the handwriting reader in pdf_handwriting.py.
const unit = /^(?:[ap]\.?m|seconds?|minutes?|hours?|days?|weeks?|months?|years?|percent|thousand|million|billion|trillion|dollars?|cents?|euros?|pounds?|yen|won|오전|오후|(?:천|만|억|조)(?:원|달러)?(?:입니다|을|이|은)?|(?:원|달러|퍼센트|시|분|초|시간|일|주|개월|년|월)(?:입니다|까지|이내|부터|에|간|을|이|은)?)[.,:;!?)\]]*$/iu;

function isQualifier(word: string) {
  return qualifier.test(word) || unit.test(word);
}

// Preserve spelling and order. Parsing as money would lose zeros, signs and OCR punctuation errors.
function quantities(words: string[]) {
  const keep = new Set<number>();
  const amounts = words.flatMap((word, at) => {
    if (!numeric.test(word)) return [];
    let left = at, right = at;
    while (left && isQualifier(words[left - 1])) left--;
    while (right + 1 < words.length && isQualifier(words[right + 1])) right++;
    for (let j = left; j <= right; j++) keep.add(j);
    return [{ key: words.slice(left, right + 1).join(" "), at }];
  });
  const selected = words.filter((_, i) => keep.has(i));
  return { amounts, keep, value: selected.join(" ") };
}

function values(text: string) {
  return quantities(text.match(/\S+/gu) ?? []).value;
}

function uniqueBoxes(lines: ReadingLine[]) {
  const boxes = new Map<string, ReadingLine | null>();
  for (const line of lines) {
    if (line.polygon?.length !== 4) continue;
    const key = JSON.stringify(line.polygon);
    boxes.set(key, boxes.has(key) ? null : line);
  }
  return boxes;
}

// For warnings only. A nearby match must never transfer a correction or a verified position.
export function reviewLinePairs(stored: Reading, proposed: Reading) {
  const old = stored.lines ?? [];
  const next = proposed.lines ?? [];
  const previous = uniqueBoxes(old);
  const fresh = uniqueBoxes(next);
  const pairs = new Map<ReadingLine, { prior: ReadingLine; source: string }>();
  const used = new Set<ReadingLine>();
  for (const [key, line] of fresh) {
    const prior = previous.get(key);
    if (line && prior) {
      pairs.set(line, { prior, source: "Stored" });
      used.add(prior);
    }
  }
  if (used.size === old.length || pairs.size === next.length) return { pairs, used };

  // Count all intersections, including small fragments of a split line.
  const positioned = (lines: ReadingLine[]) => lines.filter(l => l.polygon?.length === 4)
    .map(line => ({ line, box: bounds(line) }));
  const rows = positioned(old);
  const newRows = positioned(next);
  const candidates = new Map<ReadingLine, ReadingLine | null>();
  const counts = new Map<ReadingLine, number>();
  for (const { line: prior, box: a } of rows) {
    for (const { line, box: b } of newRows) {
      if (!overlaps(a, b)) continue;
      counts.set(prior, (counts.get(prior) ?? 0) + 1);
      const width = Math.min(a[2], b[2]) - Math.max(a[0], b[0]);
      const height = Math.min(a[3], b[3]) - Math.max(a[1], b[1]);
      const close = width >= .95 * Math.max(a[2] - a[0], b[2] - b[0])
        && height >= .95 * Math.max(a[3] - a[1], b[3] - b[1]);
      candidates.set(line, close && !candidates.has(line) ? prior : null);
    }
  }
  for (const [line, prior] of candidates) {
    if (!prior || counts.get(prior) !== 1 || used.has(prior) || pairs.has(line)) continue;
    pairs.set(line, { prior, source: "Stored nearby" });
    used.add(prior);
  }
  return { pairs, used };
}

// Match the common negative forms protected by the OCR and quote readers.
// Keep the word position so moving a negative to another clause is visible.
function negativeWords(text: string) {
  const words = text.normalize("NFC").replace(/[’＇]/gu, "'").toLowerCase()
    .match(/[\p{L}\p{N}]+(?:'[\p{L}\p{N}]+)*/gu) ?? [];
  return words.flatMap((word, i) =>
    /^(?:not|no|never|nor|none|nothing|neither|without|cannot|안)$|n't$|않|못|아니|없/u.test(word)
      ? [{ word, index: i }] : []);
}

function negations(text: string) {
  return negativeWords(text).map(({ word, index }) => `“${word}” (word ${index + 1})`).join(", ");
}

export function readingNegations(stored: Reading, proposed: Reading, edits: Record<number, string>,
  rereads: Rereads, matches = reviewLinePairs(stored, proposed)) {
  return differencesByLine(stored, proposed, edits, rereads, negations, matches.pairs);
}

export function readingNumbers(stored: Reading, proposed: Reading, edits: Record<number, string>,
  rereads: Rereads, matches = reviewLinePairs(stored, proposed)) {
  return differencesByLine(stored, proposed, edits, rereads, values, matches.pairs);
}

function differencesByLine(stored: Reading, proposed: Reading, edits: Record<number, string>,
  rereads: Rereads, extract: (text: string) => string,
  pairs: ReturnType<typeof reviewLinePairs>["pairs"]) {
  const before = Array.from(stored.text);
  const points = Array.from(proposed.text);
  const lines = proposed.lines ?? [];
  return lines.flatMap((line, index) => {
    const initial = points.slice(line.start, line.end).join("");
    const current = extract(edits[index] ?? initial);
    const seen = new Set([current]);
    const differences: { source: string; value: string }[] = [];
    function compare(source: string, text?: string) {
      if (text === undefined) return;
      const value = extract(text);
      if (seen.has(value)) return;
      differences.push({ source, value });
      seen.add(value);
    }
    const match = pairs.get(line);
    if (match) compare(match.source, before.slice(match.prior.start, match.prior.end).join(""));
    compare("Before edit", initial);
    compare("Initial OCR", line.reviewed_from);
    compare("First reading", line.original);
    compare("Handwriting alternative", proposed.alternatives?.[index]);
    for (const retry of rereads[index] ?? []) compare(retry.source, retry.text);
    return differences.length ? [{ index, current, differences }] : [];
  });
}

function bounds(line: ReadingLine): Rect {
  const xs = line.polygon.map(([x]) => x);
  const ys = line.polygon.map(([, y]) => y);
  return [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
}

function overlaps(a: Rect, b: Rect) {
  const width = Math.min(a[2], b[2]) - Math.max(a[0], b[0]);
  const height = Math.min(a[3], b[3]) - Math.max(a[1], b[1]);
  return width > 0 && height > 0 && height >= .5 * Math.min(a[3] - a[1], b[3] - b[1]);
}

type LocatedValue = { pairedStart?: number; start: number; value: string; box: Rect; rowStart: number };

// Keep each original PDF word's position until after matching. A neighbouring
// column with the same amount must not stand in for a missing word.
function storedWords(stored: Reading, text: string[]): LocatedValue[] {
  const words: LocatedValue[] = [];
  let rowStart = 0;
  let cursor = 0;
  for (const [start, end, x, y, right, bottom] of stored.words ?? []) {
    while (cursor < start && cursor < text.length) {
      if (text[cursor] === "\n") rowStart = cursor + 1;
      cursor++;
    }
    const value = text.slice(start, end).join("");
    if (value && x < right && y < bottom) words.push({ start, rowStart, value, box: [x, y, right, bottom] });
  }
  return words;
}

function adjacent(a: Rect, b: Rect) {
  const height = Math.min(a[3] - a[1], b[3] - b[1]);
  const gap = b[0] - a[2];
  return height > 0 && gap >= -.1 * height && gap <= height
    && Math.min(a[3], b[3]) - Math.max(a[1], b[1]) >= .75 * height;
}

function union(a: Rect, b: Rect): Rect {
  return [Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[2], b[2]), Math.max(a[3], b[3])];
}

type Token = { key: string; box: Rect; label: string; start: number };
type Entry = LocatedValue & { tokens: Token[] };

// Keep the original number box for matching, even when a separate unit extends
// the highlight. Only bridge short horizontal gaps on the same visual row.
function numberEntries(parts: LocatedValue[]): Entry[] {
  const entries: Entry[] = [];
  for (let i = 0; i < parts.length;) {
    const first = parts[i++];
    const group = [first];
    while (i < parts.length && adjacent(parts[i - 1].box, parts[i].box)) group.push(parts[i++]);
    const words = group.flatMap(part => (part.value.match(/\S+/gu) ?? []).map(word => ({ word, part })));
    const { amounts, keep, value } = quantities(words.map(w => w.word));
    if (!amounts.length) continue;
    const tokens = amounts.map(({ key, at }) => {
      const { box, pairedStart } = words[at].part;
      // A paired number can only satisfy its own stored occurrence.
      return { key: JSON.stringify([pairedStart, key]), box, label: key, start: words[at].part.start };
    });
    const selected = words.filter((_, j) => keep.has(j));
    entries.push({ ...selected[0].part, tokens, value,
      box: selected.reduce((box, w) => union(box, w.part.box), selected[0].part.box) });
  }
  return entries;
}

function negativeEntries(parts: LocatedValue[]): Entry[] {
  return parts.flatMap(part => {
    const tokens = negativeWords(part.value).map(({ word }) => ({ key: word, box: part.box, label: word, start: part.start }));
    return tokens.length ? [{ ...part, tokens }] : [];
  });
}

// Reflow can split or merge rows. Account for each occurrence once within the
// same area, without assigning an unmatched stored line to an editable row.
function comparePositions(stored: Reading, proposed: Reading, edits: Record<number, string>,
  { pairs, used }: ReturnType<typeof reviewLinePairs>, kind: "numbers" | "negatives") {
  const empty = { missing: [], extra: [] };
  if (stored.page_level || proposed.page_level || !proposed.lines) return empty;
  const entries = kind === "numbers" ? numberEntries : negativeEntries;
  const old = Array.from(stored.text);
  const next = Array.from(proposed.text);
  // A unit in a separate box can change while its number remains identical.
  // Leave paired lines with changed digits to the direct comparison.
  const excluded = new Set<ReadingLine>();
  const proposedParts = proposed.lines.flatMap((line, index) => {
    if (line.polygon?.length !== 4) return [];
    const value = edits[index] ?? next.slice(line.start, line.end).join("");
    const prior = pairs.get(line)?.prior;
    if (prior && (kind === "negatives" || values(value) !== values(old.slice(prior.start, prior.end).join("")))) {
      excluded.add(prior);
      return [];
    }
    return [{ start: line.start, rowStart: line.start, value, box: bounds(line), pairedStart: prior?.start }];
  });
  const storedEntries = entries(stored.lines?.length ? stored.lines.flatMap(line => {
    if (excluded.has(line) || line.polygon?.length !== 4) return [];
    const value = old.slice(line.start, line.end).join("");
    const pairedStart = used.has(line) ? line.start : undefined;
    return [{ start: line.start, rowStart: line.start, value, box: bounds(line), pairedStart }];
  }) : storedWords(stored, old));
  const available = new Map<string, (Token & { order: number })[]>();
  let order = 0;
  for (const { tokens } of entries(proposedParts)) {
    for (const token of tokens) {
      const { key } = token;
      if (!available.has(key)) available.set(key, []);
      available.get(key)!.push({ ...token, order: order++ });
    }
  }
  const rows = new Map<number, { start: number; value: string; box: Rect }>();
  for (const { start, rowStart, value, box, tokens } of storedEntries) {
    const missing: string[] = [];
    let last = -1;
    for (const token of tokens) {
      const boxes = available.get(token.key);
      const match = boxes?.findIndex(other => other.order > last && overlaps(token.box, other.box)) ?? -1;
      if (match < 0) missing.push(token.key);
      else {
        const [matched] = boxes!.splice(match, 1);
        if (kind === "numbers") last = matched.order;
      }
    }
    if (!missing.length) continue;
    const label = kind === "numbers" ? value : missing.join(" ");
    const prior = rows.get(rowStart);
    if (!prior) rows.set(rowStart, { start, value: label, box });
    else {
      prior.box = union(prior.box, box);
      prior.value += " " + label;
    }
  }
  const extra = [...available.values()].flat().sort((a, b) => a.order - b.order);
  return { missing: [...rows.values()], extra };
}

function hasPositions(stored: Reading) {
  if (!stored.lines?.length) return stored.words?.some(([, , x, y, r, b]) => r > x && b > y);
  return stored.lines.some(line => {
    if (line.polygon?.length !== 4) return false;
    const [x, y, r, b] = bounds(line);
    return r > x && b > y;
  });
}

export function readingGaps(stored: Reading, proposed: Reading, edits: Record<number, string>,
  matches = reviewLinePairs(stored, proposed)) {
  // Do not present the entire first scan as newly recognized text.
  if (!hasPositions(stored)) return { numbers: [], negatives: [], proposedOnly: [] };
  const numbers = comparePositions(stored, proposed, edits, matches, "numbers");
  const negatives = comparePositions(stored, proposed, edits, matches, "negatives");
  const byStart = new Map<number, string[]>();
  for (const token of [...negatives.extra, ...numbers.extra]) {
    if (!byStart.has(token.start)) byStart.set(token.start, []);
    byStart.get(token.start)!.push(token.label);
  }
  const proposedOnly = (proposed.lines ?? []).flatMap((line, index) => {
    const labels = byStart.get(line.start);
    return labels ? [{ index, labels }] : [];
  });
  return { numbers: numbers.missing, negatives: negatives.missing, proposedOnly };
}
