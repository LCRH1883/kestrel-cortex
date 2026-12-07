// Types and calls for GET /api/proceedings/<code>/analysis/timeline (server/analysis/api_timeline.py).

import { api } from "@caseorg/api-client/api";
import type { Precision, SourceRef } from "@caseorg/core-web/features/chronology/types";

export type Lens = "case" | "claim" | "incident" | "cross" | "party";
export type Dimension = "occurrence" | "statement";
export type VisMode = "union" | "strict";

export interface TimelineRequest {
  lens: Lens;
  claim?: string;
  incident?: string;
  party?: string;
  compare: string[];
  mode: VisMode;
  dimension: Dimension;
  from?: string;
  to?: string;
}

export interface TimelineGroup {
  id: string;
  label: string;
  order: number;
}

export interface TimelineItem {
  /** "event:12" or "account:31": the same id for the same record in every lens. */
  id: string;
  type: "event" | "account";
  event_id: number;
  account_id: number | null;
  group: string;
  label: string;
  /** Display placement: ISO date or local datetime; end exclusive. null for undated items. */
  start: string | null;
  end: string | null;
  display: "point" | "range";
  precision: Precision;
  range_meaning: "lasted" | "between" | "" | null;
  time: string | null;
  timezone: string;
  date_text: string;
  date_label: string;
  uncertain: boolean;
  cases: string[];
  disputed: boolean;
  competing_count: number;
  account_count: number;
  describes: { event_id: number; date_label: string } | null;
  /** Incidents the event belongs to (event items, every lens). */
  incidents?: { local_id: string; label: string; role: string; role_label: string }[];
  /** Event items: core/context; role in the lens subject (claim, incident, party lenses). */
  kind?: string;
  role?: string | null;
  role_label?: string | null;
  party_roles?: { role: string; role_label: string }[] | string[];
  // Account items: their own date fields are the STATEMENT date; the described event's date is in `describes`.
  relation?: string;
  relation_label?: string;
  party?: { id: number; name: string } | null;
  source?: SourceRef | null;
  recorded_on?: string | null;
  differs_from_event?: boolean;
  account_date?: string | null;
}

export interface TimelineLink {
  from: string;
  to: string;
  /** "later_account" (event → its account) or "relation" (a recorded relation between two items shown). */
  kind: "later_account" | "relation" | string;
  label: string;
  relation?: string;
  relation_id?: number;
  relation_kind?: string;
  review_status?: string;
  dispute_state?: string;
  cases?: string[];
}

export interface TimelineResponse {
  lens: Lens;
  dimension: Dimension;
  cases: string[];
  mode: VisMode;
  window: { from: string | null; to: string | null } | null;
  groups: TimelineGroup[];
  items: TimelineItem[];
  links: TimelineLink[];
  context: { earlier: TimelineItem[]; later: TimelineItem[]; undated: TimelineItem[] };
  truncated: boolean;
  /** What the lens is about (claim, incident or party lens). */
  subject?:
    | { local_id: string; title: string }
    | { local_id: string; label: string }
    | { id: number; name: string }
    | null;
  /** Optional: people and organisations in the result (party lens picker). */
  parties?: { id: number; name: string }[];
}

export function subjectText(subject: TimelineResponse["subject"]): string | undefined {
  if (!subject) return undefined;
  if ("title" in subject) return `${subject.local_id} · ${subject.title}`;
  if ("label" in subject) return `${subject.local_id} · ${subject.label}`;
  return subject.name;
}

export const LENSES: { value: Lens; label: string }[] = [
  { value: "case", label: "Master chronology" },
  { value: "claim", label: "Allegation" },
  { value: "incident", label: "Incident" },
  { value: "cross", label: "Across cases" },
  { value: "party", label: "Person or organisation" },
];

const ISO = /^\d{4}-\d{2}-\d{2}$/;

/** The timeline request in the URL (keys shared with the other analysis tabs, see ../selection.ts). */
export function readRequest(params: URLSearchParams): TimelineRequest {
  const lens = (LENSES.some((l) => l.value === params.get("lens")) ? params.get("lens") : null) as Lens | null;
  const from = params.get("from") ?? "";
  const to = params.get("to") ?? "";
  return {
    lens: lens ?? "case",
    claim: params.get("claim") || undefined,
    incident: params.get("incident") || undefined,
    party: params.get("party") || undefined,
    compare: params.getAll("compare").flatMap((c) => c.split(",")).filter(Boolean),
    mode: params.get("mode") === "strict" ? "strict" : "union",
    dimension: params.get("dimension") === "statement" ? "statement" : "occurrence",
    from: ISO.test(from) ? from : undefined,
    to: ISO.test(to) ? to : undefined,
  };
}

/** Whether the lens has what it needs to ask the server. */
export function lensReady(req: TimelineRequest): boolean {
  if (req.lens === "claim") return !!req.claim;
  if (req.lens === "incident") return !!req.incident;
  if (req.lens === "party") return !!req.party;
  if (req.lens === "cross") return req.compare.length > 0;
  return true;
}

export function timelineSearch(req: TimelineRequest): string {
  const q = new URLSearchParams();
  q.set("lens", req.lens);
  if (req.lens === "claim" && req.claim) q.set("claim", req.claim);
  if (req.lens === "incident" && req.incident) q.set("incident", req.incident);
  if (req.lens === "party" && req.party) q.set("party", req.party);
  req.compare.forEach((c) => q.append("compare", c));
  q.set("mode", req.mode);
  q.set("dimension", req.dimension);
  if (req.from) q.set("from", req.from);
  if (req.to) q.set("to", req.to);
  return q.toString();
}

export const timelineApi = {
  get: (code: string, req: TimelineRequest) =>
    api<TimelineResponse>(`proceedings/${code}/analysis/timeline?${timelineSearch(req)}`),
};
