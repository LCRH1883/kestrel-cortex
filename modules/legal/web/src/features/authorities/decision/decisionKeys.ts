// The logic of the Decision tab without the screen: which number is where, ranges, words and wording.
import type { DecisionAnswer, DecisionCopy, DecisionPart, DecisionPiece } from "./types";

/** At most this many text parts in one range (the limit of one saved passage). */
export const MAX_PARTS = 50;
/** With more unsure numbers than this, one line at the top says so and the paragraphs carry only the "?". */
export const FEW_TO_CHECK = 3;

/** Numbers a person typed for paragraphs the app was not sure of, by paragraph key. Kept on the page, never saved. */
export type Typed = Record<string, string>;

export const isNumbered = (p: DecisionPiece) => p.state !== "text";
export const numberOf = (p: DecisionPiece, typed: Typed) => p.number || typed[p.key] || "";
/** What the server accepts as a paragraph number: 15, 15.1, 15A or iv. */
export const isParagraphNumber = (s: string) => /^(\d{1,5}(\.\d{1,3}|[A-Za-z])?|[ivxlcIVXLC]{1,8})$/.test(s.trim());

const REASONS: Record<string, string> = {
  twice: "This number appears in two places, so the app cannot tell which one is meant.",
  quoted: "This may be a paragraph quoted from another decision.",
  gap: "The next number is missing in this copy, so this may be two paragraphs.",
  after_gap: "A number before this one is missing in this copy.",
  restart: "The numbers start again at 1 here, as they do in an appendix.",
  scan: "The scan is unclear here.",
  run_in: "The number is printed in the middle of a line.",
  layout: "The numbers cover only part of this copy, or two kinds of numbers are mixed.",
};
export const reasonWords = (reason: string) => REASONS[reason] ?? "The app could not read this number with certainty.";

/** The name of the margin button. */
export function buttonName(p: DecisionPiece, typed: Typed): string {
  if (p.number) return `Paragraph ${p.number}`;
  if (typed[p.key]) return `Paragraph ${typed[p.key]}, number typed by you`;
  return `Number not certain${p.page ? `, page ${p.page}` : ""}`;
}

const count = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

/** "42 numbered paragraphs", "28 paragraphs, 1 to check", "No paragraph numbers". */
export function countWords(a: Pick<DecisionAnswer, "state" | "counts">): string {
  if (a.state === "none") return "No paragraph numbers";
  if (!a.counts) return "";
  const { read, check } = a.counts;
  return check ? `${count(read + check, "paragraph", "paragraphs")}, ${check} to check`
    : count(read, "numbered paragraph", "numbered paragraphs");
}

export function copyWords(c: DecisionCopy): string {
  if (c.unofficial) return "Unofficial copy";
  if (c.ocr) return "Scan";
  return c.kind === "pdf" ? "PDF" : "Copy";
}

/** "Page 4"; in a copy without numbers "Page 3 of the PDF", which is not the page of the law report. */
export const pageWords = (page: number, c: DecisionCopy, numbered: boolean) =>
  `Page ${page}${!numbered && c.kind === "pdf" ? " of the PDF" : ""}`;

/** The numbered pieces from one key to another, in reading order. */
export function rangeOf(pieces: DecisionPiece[], from: string, to: string): DecisionPiece[] {
  const a = pieces.findIndex((p) => p.key === from), b = pieces.findIndex((p) => p.key === to);
  if (a < 0 || b < 0) return [];
  return pieces.slice(Math.min(a, b), Math.max(a, b) + 1).filter(isNumbered);
}

/** Where an arrow, Home or End key goes from a number; null for any other key. Stops at both ends. */
export function nextKey(pieces: DecisionPiece[], at: string, key: string): string | null {
  const keys = pieces.filter(isNumbered).map((p) => p.key);
  const i = keys.indexOf(at);
  const to = key === "ArrowDown" ? i + 1 : key === "ArrowUp" ? i - 1 : key === "Home" ? 0 : key === "End" ? keys.length - 1 : null;
  return to === null || !keys.length ? null : keys[Math.max(0, Math.min(keys.length - 1, to))];
}

/** Whether a range is short enough to use as one passage. */
export const fits = (range: DecisionPiece[]) => range.reduce((n, p) => n + p.parts.length, 0) <= MAX_PARTS;

export type Cited = { start: string; end: string; typed: boolean };

/** The numbers to cite for these paragraphs, or why they cannot be cited yet. */
export function citeOf(range: DecisionPiece[], typed: Typed): Cited | { why: string } {
  const first = range[0], last = range.at(-1);
  if (!first || !last) return { why: "Choose a numbered paragraph first" };
  const start = numberOf(first, typed), end = numberOf(last, typed);
  if (!start || !end) return { why: "Check the paragraph number first" };
  if (/^\d+$/.test(start) && /^\d+$/.test(end) && Number(end) < Number(start)) return { why: "These numbers are not in order" };
  return { start, end: end === start ? "" : end, typed: !first.number || !last.number };
}

export const citedWords = (c: Cited) => (c.end ? `Paragraphs ${c.start}–${c.end}` : `Paragraph ${c.start}`);

/** Printed lines joined into running text. The words themselves are never changed. */
export const runOn = (s: string) => s.replace(/\s+/g, " ").trim();

/** A printed page for reading: a full line runs on into the next one, a short line (a title, the end of a paragraph) ends there. */
export function flowLines(text: string): string {
  const lines = text.split("\n");
  const full = 0.7 * Math.max(...lines.map((l) => l.trim().length));
  return lines.map((l, i) => (i === lines.length - 1 ? l : l + (l.trim().length >= full && lines[i + 1].trim() ? " " : "\n"))).join("");
}

/** A line that starts something of its own: a list item, (a), a table row, a quotation. */
const OWN_LINE = /^\s*([-*+•–] |\d{1,3}[.)] |\(?[a-z]{1,4}\) |\||>)/i;

/**
 * A section of a web page or Markdown file for reading: the file's own line ends inside a paragraph become spaces;
 * blank lines and list items stay. Always the same length, so a place in it is a place in the saved text.
 */
export function flowSection(text: string): string {
  const lines = text.split("\n");
  return lines.map((l, i) => {
    if (i === lines.length - 1) return l;
    const next = lines[i + 1], ends = !l.trim() || !next.trim() || OWN_LINE.test(next) || / {2}$|\\$/.test(l) || /^\s*\|/.test(l);
    return l + (ends ? "\n" : " ");
  }).join("");
}

/** The words of one part as the page shows them, character for character. */
export function shownText(p: DecisionPart, lines: boolean): string {
  if (p.page === null) return p.quoted ? p.text : flowSection(p.text);
  return lines ? flowLines(p.text) : p.text;
}

/** Selected words. `lines`: a section, whose remaining line ends mean something; printed pages have none that do. */
export type Words = { key: string; text: string; lines?: boolean };
const tidy = (w: Words) => (w.lines ? w.text.split("\n").map(runOn).join("\n").replace(/\n{3,}/g, "\n\n").trim() : runOn(w.text));

/** Selected words in one string: paragraphs on lines of their own. */
export function joinWords(found: Words[]): string {
  let out = "", key = "";
  for (const f of found) {
    const text = tidy(f);
    if (!text) continue;
    out += (out && (f.key !== key || f.lines ? "\n" : " ")) + text;
    key = f.key;
  }
  return out;
}

/** The text of a range for the quotation box, and how much of it is highlighted first: headings at the end are left out. */
export function quoteText(range: DecisionPiece[]): { text: string; to: number } {
  const parts = range.flatMap((p) => p.parts.map((x) => ({ key: p.key, text: shownText(x, false), lines: x.page === null, heading: x.heading })));
  let end = parts.length;
  while (end > 1 && parts[end - 1].heading) end -= 1;
  return { text: joinWords(parts), to: joinWords(parts.slice(0, end)).length };
}

/** Where a number typed in the form is: the paragraph that was pressed when the app is not sure of it, else the one that carries it. */
export function placeOf(value: string, pressed: DecisionPiece | undefined, pieces: DecisionPiece[], typed: Typed): { key: string; typed: boolean } | null {
  const n = value.trim();
  if (pressed?.state === "check") return { key: pressed.key, typed: true };
  const sure = pieces.find((p) => p.state === "read" && p.number === n);
  if (sure) return { key: sure.key, typed: false };
  const mine = pieces.find((p) => p.state === "check" && typed[p.key] === n);
  return mine ? { key: mine.key, typed: true } : null;
}

/** The page where the law report starts, from "[2014] 3 SCR 494"; "" for a neutral citation, whose number is no page. */
export const reportPage = (citation: string) =>
  /^\d{4} \S+ \d+$/.test(citation.trim()) ? "" : /[A-Za-z.)]\s+(\d{1,5})$/.exec(citation.trim())?.[1] ?? "";

/** “words” (citation) */
export const quotation = (words: string, citation: string) => `“${words.trim()}” (${citation})`;

export function shorten(words: string, max = 90): string {
  const s = runOn(words);
  if (s.length <= max) return s;
  const half = Math.floor((max - 3) / 2);
  // Whole words only: drop the part of a word cut at either side.
  return `${s.slice(0, half + 1).replace(/\S*$/, "").trimEnd()} … ${s.slice(-half - 1).replace(/^\S*/, "").trimStart()}`;
}

/** Why "Go to paragraph" found nothing. */
export function notFoundWords(wanted: string, a: Pick<DecisionAnswer, "last_number" | "counts">): string {
  const n = Number(wanted);
  if (a.counts?.check && !(a.last_number && n > a.last_number)) {
    return `The app is not sure where paragraph ${wanted} is. Look at the paragraphs marked “?”.`;
  }
  return `There is no paragraph ${wanted} in this copy.`;
}
