/**
 * "What might be wrong" with a waiting suggestion: the words around the checks the server works out
 * (caseorg_legal/analysis/services/suggestion_checks.py). No AI writes any of them. Pure, for node --test.
 */
import type { SuggestionRow } from "./suggestionWords.ts";

export interface SuggestionCheck {
  code: string;
  level: "warning" | "note";
  /** The bold part, a sentence of its own. */
  short: string;
  text: string;
}

export interface SuggestionChecksResponse {
  key: string;
  /** Warnings first. */
  found: SuggestionCheck[];
  compared: string[];
  /** What could not be looked at. */
  skipped?: string[];
}

/** What a list row says about its checks. */
export interface RowChecks {
  warnings: number;
  notes: number;
  codes: string[];
  /** Something was compared, and neither the date nor a translation's numbers were left out, so "nothing" means something. */
  ran: boolean;
  /** The first warning, when there is one. */
  first?: { short: string; text: string };
}

/** At most this many are listed before "Show more". */
export const SHOWN = 3;
export const LEVEL_WORDS = { warning: "Warning", note: "Note" } as const;

export function shownChecks(found: SuggestionCheck[], all: boolean): { shown: SuggestionCheck[]; more: number } {
  const shown = all ? found : found.slice(0, SHOWN);
  return { shown, more: found.length - shown.length };
}

const TOPICS: [string, string][] = [
  ["quote", "the quoted words"],
  ["dates", "the dates"],
  ["references", "the reference numbers"],
  ["amounts", "the amounts"],
  ["places", "the addresses"],
  ["names", "the names"],
  ["numbers", "the numbers"],
  ["scan", "how the page was read"],
  ["version", "the file version"],
];

function joined(words: string[]): string {
  return words.length < 2 ? words.join("") : `${words.slice(0, -1).join(", ")} and ${words[words.length - 1]}`;
}

/** Said of a translation whose numbers were not compared, also under what was found in it ("" when they were). */
export const numbersWords = (skipped: string[] = []): string =>
  skipped.includes("numbers") ? "It did not check the numbers. Compare them with the original." : "";

/** What to say when nothing was found. It never says the suggestion is right. */
export function nothingWords(compared: string[], byAi: boolean, skipped: string[] = []): string[] {
  const topics = TOPICS.filter(([key]) => compared.includes(key)).map(([, words]) => words);
  const numbers = numbersWords(skipped) ? [numbersWords(skipped)] : [];
  if (!topics.length) return ["The app could not check this one. Read the source before you accept.", ...numbers];
  return [
    `The app has nothing to point out. It compared ${joined(topics)}.`,
    ...(skipped.includes("dates") ? ["It did not check the date. Compare it with the words."] : []),
    ...numbers,
    `It cannot tell if the words mean what ${byAi ? "AI" : "the suggestion"} says. Read them before you accept.`,
  ];
}

/** Kinds that only sort, label or reword something: the part shows only when there is something to say. */
const QUIET = new Set(["binder_order", "list_order", "tag", "draft_edits"]);
export const quietWhenEmpty = (kind: string): boolean => QUIET.has(kind);

const things = (n: number) => `${n} ${n === 1 ? "thing" : "things"} to check`;

/** The list's chip for a row's checks; null when they were not worked out or nothing could be compared. */
export function checksChip(checks: RowChecks | undefined): { words: string; tone: "warn" | "neutral"; found: boolean } | null {
  if (!checks) return null;
  const n = checks.warnings + checks.notes;
  if (n) return { words: things(n), tone: checks.warnings ? "warn" : "neutral", found: true };
  return checks.ran ? { words: "Nothing to point out", tone: "neutral", found: false } : null;
}

export const hasWarning = (r: SuggestionRow): boolean => (r.checks?.warnings ?? 0) > 0;

/** Before accepting several: the rows with a warning first, then the others. */
export function byWarning(rows: SuggestionRow[]): { look: SuggestionRow[]; clear: SuggestionRow[] } {
  return { look: rows.filter(hasWarning), clear: rows.filter((r) => !hasWarning(r)) };
}

/** How many other things there are beside the warning shown ("" when none). */
export function besides(checks: RowChecks | undefined): string {
  const n = (checks?.warnings ?? 0) + (checks?.notes ?? 0) - 1;
  return n > 0 ? `${n} more ${n === 1 ? "thing" : "things"} to check. Open it to read ${n === 1 ? "it" : "them"}.` : "";
}
