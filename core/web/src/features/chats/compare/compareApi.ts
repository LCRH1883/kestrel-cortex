import { useQuery } from "@tanstack/react-query";
import { api } from "@caseorg/api-client/api";
import { chatKeys } from "../api";

export type CompareStatus =
  | "media_differs"
  | "media_unavailable"
  | "identical"
  | "text_differs"
  | "time_differs"
  | "sender_differs"
  | "order_differs"
  | "only_a"
  | "only_b"
  | "outside_coverage"
  | "uncertain";

export interface CompareMessage {
  seq: number;
  sender: string;
  at: string | null;
  local: string;
  text: string;
  /** First and last line in the original file. */
  lines: [number, number];
  sha256: string;
  /** In a saved comparison: the reading it was made from no longer has this message. */
  missing?: boolean;
}

export interface CompareRow {
  status: CompareStatus;
  label: string;
  a: CompareMessage | null;
  b: CompareMessage | null;
  similarity?: number;
  /** Seconds between the two times after the offset. */
  time_delta?: number | null;
  diff?: [("equal" | "delete" | "insert"), string][];
  /** When both messages have a file in their export: whether it is the same file (equal sha256). */
  media?: { same: boolean | null; text: string };
  /** In a saved comparison: the newest review of the row, if any. */
  review?: { decision: "confirmed" | "rejected" | "rematched"; label: string } | null;
}

export interface CompareSide {
  label: string;
  version: number;
  title: string;
  platform: string;
  messages: number;
  first: string | null;
  last: string | null;
  file_sha256: string;
  timezone: string;
  /** The reading that was compared, including live results. */
  generation?: number;
}

export interface CompareResult {
  snapshot?: string;
  version: string;
  a: CompareSide;
  b: CompareSide;
  estimate: { pairs: number; offset_seconds: number; support: number; share: number; confident: boolean };
  settings: { offset_seconds: number; tolerance_seconds: number; offset_from: "estimate" | "given" };
  summary: {
    counts: Record<CompareStatus, number>;
    runs: { status: CompareStatus; count: number; from: number; to: number; middle: boolean }[];
  };
  rows: CompareRow[];
  statuses: { value: CompareStatus; label: string }[];
}

export interface CompareQuery {
  snapshot?: string;
  a: string;
  b: string;
  offset?: number;
  tolerance?: number;
}

export function compareUrl(code: string, q: CompareQuery, csv = false) {
  const p = new URLSearchParams({ a: q.a, b: q.b });
  if (q.offset != null) p.set("offset", String(q.offset));
  if (q.tolerance != null) p.set("tolerance", String(q.tolerance));
  if (q.snapshot) p.set("snapshot", q.snapshot);
  if (csv) p.set("report", "csv");
  return `proceedings/${code}/chats/compare?${p}`;
}

export function useCompare(code: string, q: CompareQuery | null) {
  return useQuery({
    queryKey: [...chatKeys.all(code), "compare", q],
    queryFn: () => api<CompareResult>(compareUrl(code, q!)),
    enabled: !!q,
    retry: false,
    staleTime: 60_000,
  });
}

/** "+9 h 00 m", "−3 m 12 s", "0". */
export function offsetText(seconds: number) {
  if (!seconds) return "0";
  const sign = seconds < 0 ? "−" : "+";
  let s = Math.abs(seconds);
  const d = Math.floor(s / 86400);
  s -= d * 86400;
  const h = Math.floor(s / 3600);
  s -= h * 3600;
  const m = Math.floor(s / 60);
  s -= m * 60;
  const parts = [d && `${d} d`, (h || d) && `${h} h`, `${String(m).padStart(h || d ? 2 : 1, "0")} m`, s && `${s} s`];
  return sign + parts.filter(Boolean).join(" ");
}
