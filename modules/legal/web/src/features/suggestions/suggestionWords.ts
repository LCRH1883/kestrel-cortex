/**
 * Inbox → AI suggestions: the words, the tabs and the row lines, for every source of AI suggestions.
 * The server maps each source's own statuses onto these four
 * (caseorg_legal/analysis/inbox_suggestions.py). Pure, so it can be tested without a browser.
 */

import type { RowChecks } from "./checkWords.ts";

export type SuggestionStatus = "suggested" | "accepted" | "rejected" | "out_of_date";
export type SuggestionSource = "proposal" | "snippet" | "analysis" | "law";
export type View = SuggestionStatus | "all";

export interface SuggestionRow {
  key: string;
  source: SuggestionSource;
  source_label: string;
  id: number;
  /** The analysis suggestion's own id (SG4), when there is one. */
  ref?: string;
  title: string;
  kind_label: string;
  status: SuggestionStatus;
  /** Why it is still waiting, when the user already looked at it ("Left unresolved"). */
  status_note: string;
  summary: string;
  created_at: string;
  by: string;
  /** Who made an AI proposal: a wording rule of this app (evidence links), or an AI model. */
  made_by?: "ai" | "rule";
  /** Evidence labels a passage or an evidence link comes from. */
  from?: string;
  /** The claim a case law suggestion is for. */
  for?: string;
  problems?: number;
  /** What to look at before accepting, on waiting rows. */
  checks?: RowChecks;
  /** The agent run that made it ("" when none), for AI proposals and passages. */
  run?: string;
  /** May be ticked and accepted together with others (inbox_accept.py). */
  can_tick?: boolean;
  /** The source's own screen, with this suggestion selected. */
  open: string;
  /** The source's full record, for AI proposals and passages. */
  item?: unknown;
}

export interface SuggestionsResponse {
  results: SuggestionRow[];
  counts: Record<SuggestionStatus, number>;
  truncated: boolean;
}

export const STATUS_WORDS: Record<View, string> = {
  suggested: "Suggested",
  accepted: "Accepted",
  rejected: "Rejected",
  out_of_date: "Out of date",
  all: "Everything",
};

/** The tabs, in order: what waits first. */
export const VIEWS: View[] = ["suggested", "accepted", "rejected", "out_of_date", "all"];

/** The statuses in the order Everything lists them, each with its chip's tone. */
export const STATUS_TONE: Record<SuggestionStatus, "info" | "ok" | "bad" | "warn"> = {
  suggested: "info",
  accepted: "ok",
  rejected: "bad",
  out_of_date: "warn",
};

/** Rows by status, in the tabs' order, without empty groups. */
export function byStatus(rows: SuggestionRow[]): { status: SuggestionStatus; rows: SuggestionRow[] }[] {
  return (Object.keys(STATUS_TONE) as SuggestionStatus[])
    .map((status) => ({ status, rows: rows.filter((r) => r.status === status) }))
    .filter((g) => g.rows.length > 0);
}

/** Who made it: AI, a rule of this app, or a person (added by hand or imported). */
export function madeBy(r: SuggestionRow): "ai" | "rule" | "hand" {
  if (r.source !== "analysis") return r.made_by ?? "ai";
  return r.by.startsWith("AI") ? "ai" : r.by.startsWith("Rule") ? "rule" : "hand";
}
export const MADE_WORDS = { ai: "AI model", rule: "Rule", hand: "By hand" } as const;

/** What the server says about a link or fact's citations; null for sources that do not count them. */
export function citationWords(r: SuggestionRow): { words: string; ok: boolean } | null {
  if (r.problems === undefined) return null;
  return r.problems === 0
    ? { words: "All citations found", ok: true }
    : { words: `${r.problems} citation ${r.problems === 1 ? "problem" : "problems"}`, ok: false };
}

export const SOURCE_WORDS: Record<SuggestionSource, string> = {
  proposal: "AI proposals",
  snippet: "Passages",
  analysis: "Links and facts",
  law: "Case law",
};
export const SOURCES = Object.keys(SOURCE_WORDS) as SuggestionSource[];

export function parseView(v: string | null): View {
  return v && v in STATUS_WORDS ? (v as View) : "suggested";
}

export function parseSource(v: string | null): SuggestionSource | undefined {
  return v && v in SOURCE_WORDS ? (v as SuggestionSource) : undefined;
}

/** How many rows each source has in the list on screen. */
export function sourceCounts(rows: SuggestionRow[]): Record<SuggestionSource, number> {
  const out = { proposal: 0, snippet: 0, analysis: 0, law: 0 };
  for (const r of rows) out[r.source] += 1;
  return out;
}

/** The rows on screen: narrowed to one agent run, one source and one kind, each only when chosen. */
export function visibleRows(
  rows: SuggestionRow[],
  source: SuggestionSource | undefined,
  more: { run?: string | null; kind?: string | null } = {},
): SuggestionRow[] {
  return rows.filter(
    (r) =>
      (!source || r.source === source) &&
      (!more.run || r.run === more.run) &&
      (!more.kind || r.kind_label === more.kind),
  );
}

/**
 * The kinds in the list (Claim, Quote, Case law…) with how many rows each has, most first, then by name. The kind
 * the user chose stays in the list with 0 when the rows on screen have none, so it can still be seen and cleared.
 */
export function kindCounts(rows: SuggestionRow[], chosen?: string | null): { kind: string; count: number }[] {
  const by = new Map<string, number>();
  for (const r of rows) if (r.kind_label) by.set(r.kind_label, (by.get(r.kind_label) ?? 0) + 1);
  if (chosen && !by.has(chosen)) by.set(chosen, 0);
  return [...by]
    .map(([kind, count]) => ({ kind, count }))
    .sort((a, b) => b.count - a.count || a.kind.localeCompare(b.kind));
}

/** An agent run's id short enough to read in a line ("run-1a2b3c4d"). */
export function shortRun(id: string): string {
  return id.length > 12 ? id.slice(0, 12) : id;
}
