import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, apiUrl } from "@caseorg/api-client/api";
import { chatKeys } from "../api";
import type { CompareMessage, CompareQuery, CompareResult, CompareRow } from "./compareApi";

export type ReviewDecision = "confirmed" | "rejected" | "rematched";

/** A shape for every review, always next to its word. */
export const REVIEW_MARK: Record<ReviewDecision, string> = { confirmed: "✓", rejected: "✗", rematched: "↔" };

/** One review of a row. Reviews are only ever added; the newest is the row's state. */
export interface MatchReview {
  id: number;
  decision: ReviewDecision;
  label: string;
  note: string;
  by: string;
  at: string;
  /** For a match by hand: the message on the other side it was matched to. */
  target: (CompareMessage & { side: "a" | "b" }) | null;
}

export interface SavedRow extends CompareRow {
  id: number;
  position: number;
  review: MatchReview | null;
  reviews: MatchReview[];
}

/** A saved comparison without its rows, as the list shows it. */
export interface SavedHead extends Omit<CompareResult, "rows" | "statuses"> {
  id: number;
  total: number;
  note: string;
  created_at: string;
  created_by: string;
  /** Rows with at least one review. */
  reviewed?: number;
}

export interface SavedComparison extends SavedHead {
  rows: SavedRow[];
  statuses: CompareResult["statuses"];
  start: number;
}

export interface ReviewBody {
  decision: ReviewDecision;
  note?: string;
  target_side?: "a" | "b";
  target_seq?: number;
}

const PAGE = 2000;
const root = (code: string) => `proceedings/${code}/chats/comparisons`;
const keys = {
  list: (code: string) => [...chatKeys.all(code), "comparisons"] as const,
  one: (code: string, id: number) => [...chatKeys.all(code), "comparisons", id] as const,
};

export const savedReportUrl = (code: string, id: number) => apiUrl(`${root(code)}/${id}/report`);
/** The most rows a PDF report lists (compare_pdf.MAX_ROWS); a longer comparison has the CSV only. */
export const PDF_MAX_ROWS = 10_000;
/** The same report as a PDF; without notes for sharing (the review decisions stay). */
export const savedReportPdfUrl = (code: string, id: number, notes = true) =>
  apiUrl(`${root(code)}/${id}/report-pdf${notes ? "" : "?notes=0"}`);

export function useSavedComparisons(code: string) {
  return useQuery({
    queryKey: keys.list(code),
    queryFn: () => api<{ comparisons: SavedHead[] }>(root(code)),
  });
}

/** One saved comparison with every stored row (loaded page by page). */
export function useSavedComparison(code: string, id: number | undefined) {
  return useQuery({
    queryKey: keys.one(code, id ?? 0),
    queryFn: async () => {
      const first = await api<SavedComparison>(`${root(code)}/${id}?limit=${PAGE}`);
      const rows = [...first.rows];
      while (rows.length < first.total) {
        const next = await api<SavedComparison>(`${root(code)}/${id}?start=${rows.length}&limit=${PAGE}`);
        if (!next.rows.length) break;
        rows.push(...next.rows);
      }
      return { ...first, rows };
    },
    enabled: id != null,
    retry: false,
    staleTime: 60_000,
  });
}

export function useSaveComparison(code: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: CompareQuery & { note?: string }) =>
      api<SavedHead>(root(code), { method: "POST", body: JSON.stringify(body) }),
    onSuccess: () => client.invalidateQueries({ queryKey: keys.list(code) }),
  });
}

/** Add a review to a row; the answer is the row with its reviews, put straight into the loaded comparison. */
export function useReviewRow(code: string, id: number) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ row, ...body }: ReviewBody & { row: number }) =>
      api<SavedRow>(`${root(code)}/${id}/rows/${row}/review`, { method: "POST", body: JSON.stringify(body) }),
    onSuccess: (row) => {
      client.setQueryData<SavedComparison>(keys.one(code, id), (d) =>
        d ? { ...d, rows: d.rows.map((r) => (r.id === row.id ? row : r)) } : d,
      );
      client.invalidateQueries({ queryKey: keys.list(code) });
    },
  });
}
