/** Inbox → AI suggestions: ticking several and accepting them at once. Pure, so it can be tested without a browser. */
import { hasWarning } from "./checkWords.ts";
import type { SuggestionRow } from "./suggestionWords.ts";

/** The most the server accepts in one go (caseorg_legal/analysis/inbox_accept.py). */
export const MOST = 100;

export interface AcceptOutcome {
  accepted: string[];
  refused: { key: string; reason: string }[];
}

export interface AcceptResult {
  /** What was accepted, in words. */
  text: string;
  /** What was not, by title, with why. */
  refused: { key: string; title: string; reason: string }[];
}

/** The rows on screen that may be ticked. */
export const tickable = (rows: SuggestionRow[]): SuggestionRow[] => rows.filter((r) => r.can_tick);

/** The ticked rows still on screen: a filter never leaves something ticked out of sight. */
export const tickedRows = (rows: SuggestionRow[], ticked: ReadonlySet<string>): SuggestionRow[] =>
  tickable(rows).filter((r) => ticked.has(r.key)).slice(0, MOST);

/** The rows "Select all" ticks: those that may be ticked and have no warning. Notes alone do not leave a row out. */
const forAll = (rows: SuggestionRow[]): SuggestionRow[] => tickable(rows).filter((r) => !hasWarning(r)).slice(0, MOST);

/** Tick every row without a warning, up to the most at once, beside those ticked by hand; or clear them all. */
export const tickAll = (rows: SuggestionRow[], on: boolean, ticked: ReadonlySet<string> = new Set()): Set<string> =>
  new Set(on ? [...ticked, ...forAll(rows).map((r) => r.key)] : []);

/** The heading's tick box: whether everything it ticks is ticked, and its label. */
export function allTicked(rows: SuggestionRow[], ticked: ReadonlySet<string>) {
  const can = tickable(rows);
  const all = forAll(rows);
  const checked = all.length > 0 && all.every((r) => ticked.has(r.key));
  const skips = can.some(hasWarning);
  const first = can.length - can.filter(hasWarning).length > MOST ? `Select the first ${MOST}` : "Select all";
  return {
    checked,
    some: !checked && tickedRows(rows, ticked).length > 0,
    /** Every row that may be ticked has a warning: each is ticked by hand. */
    disabled: all.length === 0,
    label: skips ? `${first} without warnings` : first,
  };
}

export const countWords = (n: number): string => `${n} ${n === 1 ? "suggestion" : "suggestions"}`;

/**
 * A suggestion is accepted only as it was shown: a passage's revision goes along, and the codes of the things to check,
 * so that the server can stop at a new warning.
 */
export const acceptItems = (rows: SuggestionRow[]): { key: string; revision?: number; seen?: string[] }[] =>
  rows.map((r) => {
    const revision = r.source === "snippet" ? (r.item as { revision?: number } | undefined)?.revision : undefined;
    return { key: r.key, ...(revision ? { revision } : {}), ...(r.checks ? { seen: r.checks.codes } : {}) };
  });

export function acceptResult(sent: SuggestionRow[], outcome: AcceptOutcome): AcceptResult {
  const titles = new Map(sent.map((r) => [r.key, r.title]));
  const text = `Accepted ${countWords(outcome.accepted.length)}.`;
  return {
    text: outcome.refused.length ? `${text} ${countWords(outcome.refused.length)} could not be accepted.` : text,
    refused: outcome.refused.map((r) => ({ ...r, title: titles.get(r.key) ?? r.key })),
  };
}
