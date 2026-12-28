// Calls for the gaps page: gaps and gap tasks, review impact, source origins.
// Endpoints: server/analysis/api_gaps.py, server/analysis/api_origins.py. Shapes: ../insights/types.ts.

import { api, apiDelete, ApiError } from "@caseorg/api-client/api";
import type {
  GapsResponse,
  GapTaskRef,
  GapType,
  ImpactResponse,
  OriginCheckStatus,
  OriginComparison,
  OriginGroup,
  OriginsResponse,
  OriginStatus,
} from "../insights/types";

export type GapState = "open" | "tasked" | "not_pursued" | "all";
export type ImpactTarget = { kind: "prop" | "inference" | "use"; id: string };

export interface GapTaskIn {
  key: string;
  title?: string;
  priority?: "low" | "normal" | "high" | "urgent";
  status?: "todo" | "waiting" | "not_pursued";
  rationale?: string;
  due_date?: string | null;
}

const P = (code: string) => `proceedings/${encodeURIComponent(code)}/analysis`;
const json = (method: string, body: unknown): RequestInit => ({ method, body: JSON.stringify(body) });

export const gapsKeys = {
  all: (code: string) => ["analysis-gaps", code] as const,
  gaps: (code: string, q: string) => ["analysis-gaps", code, "list", q] as const,
  impact: (code: string, t: ImpactTarget) => ["analysis-gaps", code, "impact", t.kind, t.id] as const,
  origins: (code: string) => ["analysis-gaps", code, "origins"] as const,
  originCheck: (code: string) => ["analysis-gaps", code, "origin-check"] as const,
};

export function gapsQuery(f: { type?: string; claim?: string; state?: string }) {
  const q = new URLSearchParams();
  if (f.type) q.set("type", f.type);
  if (f.claim) q.set("claim", f.claim);
  if (f.state && f.state !== "open") q.set("state", f.state);
  return q.toString();
}

export const gapsApi = {
  gaps: (code: string, q: string) => api<GapsResponse>(`${P(code)}/gaps${q ? `?${q}` : ""}`),
  createTask: (code: string, body: GapTaskIn) => api<GapTaskRef>(`${P(code)}/gaps/tasks`, json("POST", body)),
  impact: (code: string, t: ImpactTarget) =>
    api<ImpactResponse>(`${P(code)}/impact?${new URLSearchParams({ [t.kind]: t.id })}`),

  origins: (code: string, signal: AbortSignal) =>
    api<OriginsResponse>(`${P(code)}/source-origins`, { signal, cache: "no-store" }),
  originCheck: (code: string) => api<OriginCheckStatus>(`${P(code)}/origin-suggestions/check`),
  startOriginCheck: (code: string) => api<OriginCheckStatus>(`${P(code)}/origin-suggestions/check`, json("POST", {})),
  compareOrigin: (code: string, key: string, signal: AbortSignal) =>
    api<OriginComparison>(`${P(code)}/origin-suggestions/compare?${new URLSearchParams({ key })}`, { signal, cache: "no-store" }),
  decideOrigin: (code: string, body: { key: string; answer: "same" | "separate"; confirmed?: boolean }) =>
    api<OriginGroup>(`${P(code)}/origin-suggestions/decide`, json("POST", body)),
  createOrigin: (code: string, body: {
    label: string; basis?: string; review_status?: OriginStatus; item_ids: number[]; candidate?: string;
  }) =>
    api<OriginGroup>(`${P(code)}/source-origins`, json("POST", body)),
  updateOrigin: (
    code: string,
    localId: string,
    body: { revision: number; label?: string; basis?: string; review_status?: OriginStatus },
  ) => api<OriginGroup>(`${P(code)}/source-origins/${encodeURIComponent(localId)}`, json("PATCH", body)),
  deleteOrigin: (code: string, localId: string) => apiDelete(`${P(code)}/source-origins/${encodeURIComponent(localId)}`),
  addMember: (code: string, localId: string, body: { item_id: number; note?: string }) =>
    api<OriginGroup>(`${P(code)}/source-origins/${encodeURIComponent(localId)}/members`, json("POST", body)),
  removeMember: (code: string, memberId: number) => apiDelete(`${P(code)}/source-origin-members/${memberId}`),
};

/** Plain labels for every gap type (the server sends `type_label` on rows; these cover counts without rows). */
export const GAP_TYPE_LABELS: Record<GapType, string> = {
  unsupported_premise: "Required premise has no supporting source",
  contested_premise: "Premise is challenged",
  unsupported_element: "Element has no supporting proposition",
  missing_authority: "No authority recorded",
  unverified_authority: "Authority pinpoint not checked",
  unknown_date: "Date unknown",
  unprocessed_document: "Document not processed",
  provenance: "Possible common origin not reviewed",
  missing_binder: "No binder placement",
  missing_document: "Document to obtain",
  other: "Other analysis gap",
};

export const STATE_OPTIONS: { value: GapState; label: string; hint: string }[] = [
  { value: "open", label: "Open", hint: "No task yet, or its task is still open" },
  { value: "tasked", label: "With a task", hint: "An open task exists for the gap" },
  { value: "not_pursued", label: "Not pursued", hint: "Closed with a rationale" },
  { value: "all", label: "All", hint: "Every current gap, including those with done or cancelled tasks" },
];

/** The review-impact target a gap row points at, when it is a proposition, a reasoning step or an evidence use. */
export function impactTargetOf(target: { kind: string; id: number; local_id?: string }): ImpactTarget | null {
  if (target.kind === "prop") return { kind: "prop", id: target.local_id ?? String(target.id) };
  if (target.kind === "inference") return { kind: "inference", id: target.local_id ?? String(target.id) };
  if (target.kind === "use") return { kind: "use", id: String(target.id) };
  return null;
}

export function errorText(e: unknown, what: string): string {
  if (e instanceof ApiError) {
    if (e.status === 501) return `The ${what} service is not available yet.`;
    if (e.status === 409 && e.data?.code === "stale_revision") return "This changed elsewhere. The latest version is shown; try again.";
    return e.message;
  }
  return e instanceof Error ? e.message : `Could not load the ${what}.`;
}
