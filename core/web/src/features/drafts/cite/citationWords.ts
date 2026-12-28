// The citation check of a saved draft (server: drafts/citation_check.py) and its words on screen. "Checked by the app" is
// said in full every time: the app compared words; nobody is said to have checked anything.

export type CitationState = "checked" | "to_check" | "needs_source" | "mismatch";

/** What the app can change in the draft for a citation (server: drafts/citation_fix.py). */
export type CitationFix = "use_source_words" | "use_page" | "set_source";

export interface DiffPart { kind: "same" | "yours" | "source"; text: string }

export interface CitationRow {
  key: string;
  state: CitationState;
  reason: string;
  kind: "passage" | "link" | "label" | "marker" | "quotation" | "unavailable" | "case" | "legislation";
  paragraph: number | null;
  /** The start of the paragraph it stands in. */
  paragraph_text: string;
  /** Its line in the Markdown text; null in Word. */
  line: number | null;
  /** Words of the draft at that place, to search for. */
  find: string;
  label: string;
  title: string;
  version: number | null;
  page_label: string;
  open_url: string | null;
  /** Said of the source itself: a pinpoint not verified, a section that changed. */
  notes: string[];
  /** The decision a passage or label is also cited as. */
  cited_as: string;
  cited_url: string | null;
  draft_words: string;
  source_words: string;
  diff: DiffPart[];
  left_out: string[];
  in_brackets: boolean;
  negation: boolean;
  found_page: number | null;
  found_place: string;
  newer: { version: number; same_words: boolean | null; open_url: string } | null;
  scanned: boolean;
  not_for_court: boolean;
  fixes: CitationFix[];
}

export interface UnusedPassage {
  link_id: number;
  label: string;
  title: string;
  version: number;
  page_label: string;
  original_quote: string;
  open_url: string;
}

export interface CitationCheck {
  revision: number;
  state: "ok" | "withheld";
  total: number | null;
  counts: Record<CitationState, number> | null;
  scanned: number | null;
  rows: CitationRow[];
  unused: UnusedPassage[];
  truncated: boolean;
}

export const WITHHELD = "Citations are not counted while a source is not available here";

/** What needs a person first. */
export const TO_FIX: CitationState[] = ["mismatch", "needs_source", "to_check"];

export const STATE_WORDS: Record<CitationState, string> = {
  checked: "Checked by the app",
  to_check: "To check",
  needs_source: "Needs a source",
  mismatch: "Quote does not match",
};

export const many = (n: number, one: string, more: string) => `${n} ${n === 1 ? one : more}`;
const citations = (n: number) => many(n, "citation", "citations");

export interface LinePart { state: CitationState; text: string }

/** The line under a draft: how many citations, and one part for each state there is. No citations: no line. */
export function lineParts(check: CitationCheck): { total: string; parts: LinePart[]; short: string } | null {
  if (check.state !== "ok" || !check.total || !check.counts) return null;
  const { total, counts } = check;
  if (counts.checked === total) {
    const text = total === 1 ? "checked by the app" : "all checked by the app";
    return { total: `${citations(total)},`, parts: [{ state: "checked", text }], short: `${citations(total)}, ${text}` };
  }
  const words: Record<CitationState, string> = {
    checked: `${counts.checked} checked by the app`,
    to_check: `${counts.to_check} to check`,
    needs_source: many(counts.needs_source, "needs a source", "need a source"),
    mismatch: many(counts.mismatch, "quote does not match", "quotes do not match"),
  };
  const parts = (["checked", "to_check", "needs_source", "mismatch"] as const)
    .filter((state) => counts[state] > 0)
    .map((state) => ({ state, text: words[state] }));
  return { total: citations(total), parts, short: `${citations(total)} · ${total - counts.checked} to look at` };
}

/** The whole line as one sentence, for a screen reader after a save. */
export function lineSentence(check: CitationCheck): string {
  const line = lineParts(check);
  return line ? [line.total.replace(/,$/, ""), ...line.parts.map((p) => p.text)].join(", ") : "";
}

/** The first group that needs a person. */
export const firstToFix = (check: CitationCheck) => TO_FIX.find((s) => (check.counts?.[s] ?? 0) > 0);

const isLaw = (row: CitationRow) => row.kind === "case" || row.kind === "legislation";

const SAID: Record<string, (row: CitationRow) => string> = {
  same_words: () => "The quote has the same words as the source.",
  marked_changes: (r) => {
    const marked = [r.left_out.length > 0 && "words left out", r.in_brackets && "words changed in brackets"].filter(Boolean);
    return `The same words, with changes you marked: ${marked.join(", ")}.`;
  },
  found: (r) => (isLaw(r) || !r.page_label ? "It opens here. No quote to compare." : "Page found. No quote to compare."),
  short_words: () => "The few words in quotation marks are not there. They may be a name or a term.",
  negation_left_out: () => "The words left out or replaced include “not”, “never” or “no”.",
  newer_version: (r) => {
    const words = r.newer?.same_words;
    return `${r.label} now has version ${r.newer?.version}.${words === true ? " The words are there too." : words === false ? " The words are not the same there." : ""}`;
  },
  read_again: () => "The text of this file was read again since, and reads differently.",
  page_missing: () => "That page is not in the file.",
  does_not_open: () => "This does not open from this case.",
  no_text: () => "There is no text here to compare the words with.",
  not_compared: () => "Not compared: this draft and its sources are too long for one check.",
  quote_not_found: () => "The quoted words were not found in the source.",
  notes: () => "",
  place_unsure: (r) => `The words are in the decision. The app cannot tell whether they are at ${r.page_label || "the place cited"}.`,
  source_unavailable: () => "A source is no longer available here. This draft's use was approved.",
  marker: () => "",
  no_source: () => "This quote names no source.",
  changed_words: () => "",
  other_page: (r) => `Found at ${r.found_place}, not ${r.page_label || "the place cited"}.`,
};

/** What was found, in one or a few short sentences. */
export function reasonLines(row: CitationRow): string[] {
  const out = [SAID[row.reason]?.(row) ?? "", ...row.notes.map((n) => (/[.!?]$/.test(n) ? n : `${n}.`))];
  if (row.reason === "changed_words" && row.found_place) out.push(`The nearest words are at ${row.found_place}.`);
  if (row.negation && row.state === "mismatch") out.push("A “not”, “never” or “no” differs.");
  if (row.scanned) out.push(row.state === "mismatch" ? "The scan may have been misread. Look at the page first." : "Read from a scan. Check the wording by eye.");
  return out.filter(Boolean);
}

/** The words on a button that changes the draft. */
export function fixWords(row: CitationRow, fix: CitationFix): string {
  if (fix === "use_page") return `Change to ${row.found_place.replace(/^PDF /, "")}`;
  return fix === "set_source" ? "Choose a source" : "Use the source’s words";
}

/** The two wordings, each with the parts the other does not have. */
export function wordings(row: CitationRow): { draft: DiffPart[]; source: DiffPart[] } {
  const only = (kind: DiffPart["kind"], words: string): DiffPart[] =>
    row.diff.length ? row.diff.filter((p) => p.kind === "same" || p.kind === kind) : words ? [{ kind: "same", text: words }] : [];
  return { draft: only("yours", row.draft_words), source: only("source", row.source_words) };
}

/** Rows that need a person, grouped: what is wrong first, then what the app cannot say. */
export const toFix = (rows: CitationRow[]) => TO_FIX.flatMap((state) => rows.filter((r) => r.state === state));

/** Checked places in files of the case; checked law is in the table of authorities. */
export const checkedFiles = (rows: CitationRow[]) => rows.filter((r) => r.state === "checked" && !isLaw(r));

/** Which of several equal places in the draft a row is, counted from 0. */
export function occurrence(rows: CitationRow[], row: CitationRow): number {
  const before = rows.slice(0, rows.findIndex((r) => r.key === row.key));
  const count = (text: string) => (row.find ? text.split(row.find).length - 1 : 0);
  // Several rows can stand in one paragraph; only those with the same words matter.
  return before.filter((r) => count(r.find) > 0).length;
}
