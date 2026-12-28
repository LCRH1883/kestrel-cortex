import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { api } from "@caseorg/api-client/http";
import { investigationUrl } from "./data";
import { originalUrl, readingSuffix } from "./evidenceData";
import type { Finding } from "./reportData";

export const matchStates = {
  new: "New", following: "Follow up", reviewed: "Reviewed", dismissed: "Dismissed", existing: "Existing", all: "All matches",
} as const;
export type MatchFilter = keyof typeof matchStates;
export type MatchState = Exclude<MatchFilter, "all">;
export type Decision = Exclude<MatchState, "existing">;
export type SearchTarget = "originals" | "records";
export interface SavedSearch {
  id: number; name: string; query: string; target: SearchTarget; active: boolean;
  single_series: boolean; dataset_title?: string; checked_at: string | null; counts: Partial<Record<MatchState, number>>;
}
export interface ReviewOverview {
  searches: SavedSearch[]; counts: Record<MatchState, number>; pending: boolean;
  due: number; flags_due: number; findings_due: number;
}
export interface Match {
  id: number; search_id: number; name: string; state: MatchState; note: string; revision: number;
  follow_up_on: string | null; updated_at: string; original_id: number; title: string; filename: string;
  version: number; imported_at: string; visual_page?: number | null; page: number | null; record: number | null; edition: string | null;
  record_label?: string | null; transcript_line?: number | null;
}
export interface MatchDetail extends Match {
  context: {
    kind: "text" | "csv" | "file" | "media"; before: string; match: string; after: string; location: string;
    can_cite: boolean; truncated_start: boolean; truncated_end: boolean;
  };
  sha256: string;
}
export interface MatchPage { matches: Match[]; total: number; page: number; page_size: number }

export const queues = {
  pending: "Findings to review", scheduled: "Scheduled", reviewed: "Reviewed findings",
  flags: "Flagged evidence", completed: "Completed flags", entities: "Possible matches",
  sources: "Unassessed sources", places: "Unresolved places", events: "Undated events",
} as const;
export type Queue = keyof typeof queues;
export interface FindingItem {
  id: number; title: string; finding: Finding; queue: Queue; token: string; flags: string[]; due: string | null;
  changed: boolean; note: string; reviewed_at: string | null;
}
export interface EvidenceFlag {
  id: number; original_id: number; anchor_id: number | null; title: string; version: number; locator: string;
  note: string; due_on: string | null; completed_at: string | null; revision: number;
}
export interface EntityPair {
  id: number; title: string; other_id: number; other_title: string; kind: string;
  reasons: string[]; identifier_conflict: boolean;
}
export interface QueuePage {
  counts: Record<Queue, number>; page: number; page_size: number;
  items: (FindingItem | EvidenceFlag | EntityPair | { id: number; title: string; filename?: string; version?: number })[];
}
export const reviewPath = (id: number) => `investigations/${id}/review`;
export const reviewKey = (id: number) => ["investigations", id, "review"] as const;
export const reviewUrl = (id: number) => investigationUrl(id, "review");
export const matchUrl = (id: number, search: number, state: MatchFilter = "all") =>
  `${reviewUrl(id)}?search=${search}&state=${state}`;
export function evidenceUrl(id: number, row: Match) {
  const suffix = row.record ? `&row=${row.record}` : readingSuffix(row.page, row.visual_page, row.transcript_line);
  return originalUrl(id, row.original_id) + suffix;
}
export function localDay() {
  const now = new Date();
  return [now.getFullYear(), String(now.getMonth() + 1).padStart(2, "0"), String(now.getDate()).padStart(2, "0")].join("-");
}
export function useLocalDay() {
  const [day, setDay] = useState(localDay);
  useEffect(() => {
    const midnight = new Date();
    midnight.setHours(24, 0, 0, 0);
    const update = () => setDay(localDay());
    const timer = window.setTimeout(update, Math.max(100, midnight.getTime() - Date.now() + 100));
    window.addEventListener("focus", update);
    return () => { window.clearTimeout(timer); window.removeEventListener("focus", update); };
  }, [day]);
  return day;
}
export function countMatches(counts: SavedSearch["counts"], state: MatchFilter = "all") {
  return state === "all" ? Object.values(counts).reduce((sum, count) => sum + count, 0) : counts[state] ?? 0;
}
export function useReviewOverview(id: number) {
  const today = useLocalDay();
  return useQuery({
    queryKey: [...reviewKey(id), "overview", today], gcTime: 0,
    queryFn: async ({ signal }) => {
      const path = reviewPath(id);
      const summary = await api<ReviewOverview>(`${path}?today=${today}`, { signal });
      // A worker normally checks each receipt. Resume an interrupted scan in bounded chunks.
      if (summary.pending) return api<ReviewOverview>(`${path}/check?today=${today}`, { method: "POST", signal });
      return summary;
    },
    refetchInterval: query => query.state.data?.pending ? 1500 : 30000,
    refetchIntervalInBackground: false,
  });
}
