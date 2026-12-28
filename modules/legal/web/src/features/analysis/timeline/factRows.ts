import { api } from "@caseorg/api-client/api";
import type { PendingTimelineGroup } from "./api";

export interface PendingFactRow {
  id: string;
  label: string;
  action: string;
  /** What happened, in a few of the source's own words. Older servers do not send it. */
  title?: string;
  attribution: string;
  date: { written: string; precision: "day" | "month" | "unplaced"; sort: string | null; readings: string[] };
  possible_conflicts?: string[];
  possible_duplicates: { id: number; label: string }[];
}

export const factChronologyKey = (code: string) => ["fact-chronology", code];
export const pendingFacts = (code: string) =>
  api<{ results: PendingFactRow[]; groups?: PendingTimelineGroup[]; limited: boolean }>(`proceedings/${encodeURIComponent(code)}/intelligence/facts/chronology`);

export function factSection(fact: PendingFactRow, from: string, to: string): number {
  const { sort, precision } = fact.date;
  if (!sort) return 3;
  const lower = precision === "month" ? from.slice(0, 7) : from;
  const upper = precision === "month" ? to.slice(0, 7) : to;
  return lower && sort < lower ? 1 : upper && sort > upper ? 2 : 0;
}
