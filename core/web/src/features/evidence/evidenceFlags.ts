export const IMPORTANCE = {
  critical: "Critical",
  important: "Important",
  potential: "Potential",
  background: "Background",
} as const;

export type Importance = keyof typeof IMPORTANCE;
export type EvidenceFlag = {
  label: string;
  title: string;
  anchor_id: number | null;
  version: number | null;
  page_start: number | null;
  quote: string;
  /** A transcript's lines without the file's line numbers, to show instead of `quote`. */
  words?: string;
  importance: Importance;
  note: string;
};
export type FlagPage = { results: EvidenceFlag[]; count: number };
export type FlagChange = { label: string; anchor_id: number | null; importance: Importance | null; note?: string };

export type FlagFilters = {
  q?: string;
  importance?: Importance;
  kind?: "file" | "passage";
  label?: string;
  linked?: "yes" | "no";
  direction?: "supports" | "contradicts" | "context";
  target?: string;
};
type FlagRequest = FlagFilters & { page?: number; page_size?: number };

export const FLAG_PAGE_SIZE = 25;

function oneOf<T extends string>(value: string | null, choices: readonly T[]): T | undefined {
  return choices.find((choice) => choice === value);
}

export function readFlagFilters(params: URLSearchParams): FlagFilters {
  return {
    q: params.get("q")?.trim() || undefined,
    importance: oneOf(params.get("importance"), Object.keys(IMPORTANCE) as Importance[]),
    kind: oneOf(params.get("kind"), ["file", "passage"]),
    label: params.get("label")?.trim() || undefined,
    linked: oneOf(params.get("linked"), ["yes", "no"]),
    direction: oneOf(params.get("direction"), ["supports", "contradicts", "context"]),
    target: params.get("target")?.trim() || undefined,
  };
}

export function readFlagPage(params: URLSearchParams): number {
  const value = params.get("page") ?? "";
  const page = Number(value);
  return /^\d+$/.test(value) && Number.isSafeInteger(page) && page > 0 ? page : 1;
}

function appendFilters(params: URLSearchParams, filters: FlagRequest) {
  for (const [key, value] of Object.entries(filters)) {
    if (value !== undefined && value !== "") params.set(key, String(value));
  }
  return params;
}

export function flaggedEvidenceParams(filters: FlagFilters = {}, page = 1) {
  return appendFilters(new URLSearchParams({ view: "flagged" }), { ...filters, page: page > 1 ? page : undefined });
}

export function evidenceFlagsPath(code: string, filters: FlagRequest = {}) {
  const query = appendFilters(new URLSearchParams(), filters);
  return `proceedings/${encodeURIComponent(code)}/evidence-flags${query.size ? `?${query}` : ""}`;
}

export function evidenceFlagKey(label: string, anchorId: number | null) {
  return JSON.stringify([label, anchorId]);
}

export function toggledImportance(current: Importance | null): Importance | null {
  return current === null ? "important" : null;
}

export function removesFlagNote(importance: Importance | null, note?: string): boolean {
  return importance === null && Boolean(note);
}
