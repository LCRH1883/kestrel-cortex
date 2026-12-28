import type { KeyEventSort } from "../insights/types";

export type ColumnKey = "priority" | "coverage" | "degree" | "sources" | "dispute" | "gaps" | "betweenness" | "articulation" | "bridges" | "cases";

export interface Column {
  key: ColumnKey;
  label: string;
  /** Said on hover: what the number counts. */
  hint?: string;
  sort?: KeyEventSort;
  num?: boolean;
}

/** One column per indicator, beside the user's own priority. */
export const COLUMNS: Column[] = [
  { key: "priority", label: "Your priority", hint: "Your own review", sort: "priority" },
  { key: "coverage", label: "Claims it touches", hint: "Allegations and elements linked to the event", sort: "issue_coverage" },
  { key: "degree", label: "Connections", hint: "Events joined to this one", sort: "degree", num: true },
  { key: "sources", label: "Sources", hint: "Distinct origins", sort: "independent_sources", num: true },
  { key: "dispute", label: "In dispute", sort: "dispute" },
  { key: "gaps", label: "Gaps", sort: "gaps", num: true },
  { key: "betweenness", label: "Between other events", hint: "Betweenness, 0 to 1", sort: "betweenness", num: true },
  { key: "articulation", label: "Joins separate parts", hint: "Articulation point", sort: "articulation" },
  { key: "bridges", label: "Incidents joined", hint: "Two or more" },
  { key: "cases", label: "Cases", sort: "cross_case" },
];
export const DEFAULT_COLUMNS: ColumnKey[] = ["priority", "coverage", "degree", "sources"];

const STORE = "caseorg:key-events-columns";
const KEYS = new Set<string>(COLUMNS.map((c) => c.key));

export function readColumns(): ColumnKey[] {
  try {
    const saved: unknown = JSON.parse(localStorage.getItem(STORE) ?? "null");
    if (Array.isArray(saved)) return saved.filter((k): k is ColumnKey => KEYS.has(k));
  } catch {
    // Storage blocked or damaged: the usual columns.
  }
  return DEFAULT_COLUMNS;
}

export function saveColumns(keys: ColumnKey[]) {
  try {
    localStorage.setItem(STORE, JSON.stringify(keys));
  } catch {
    // Kept for this visit only.
  }
}

/** The chosen columns in their fixed order, always with the one the list is sorted by. */
export const shownColumns = (chosen: ColumnKey[], sort: KeyEventSort) =>
  COLUMNS.filter((c) => chosen.includes(c.key) || c.sort === sort);
