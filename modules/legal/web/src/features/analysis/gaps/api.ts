// Calls for the gaps page: gaps and gap tasks, review impact, source origins.
// Endpoints: server/analysis/api_gaps.py, server/analysis/api_origins.py. Shapes: ../insights/types.ts.

import { api, ApiError, csrfHeader } from "@caseorg/api-client/api";
import type {
  GapsResponse,
  GapTaskRef,
  GapType,
  ImpactResponse,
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

/** DELETE that tolerates an empty 204 and keeps the server's reason on refusal. */
async function del(path: string): Promise<void> {
  const res = await fetch(`/api/${path}`, {
    method: "DELETE",
    credentials: "same-origin",
    headers: { "X-CSRFToken": csrfHeader(), Accept: "application/json" },
  });
  if (!res.ok) {
    let detail = res.statusText;
    let data: Record<string, unknown> | undefined;
    try {
      data = await res.json();
      detail = (data?.detail as string) ?? detail;
    } catch {
      /* no body */
    }
    throw new ApiError(res.status, detail, data);
  }
}

export const gapsKeys = {
  all: (code: string) => ["analysis-gaps", code] as const,
  gaps: (code: string, q: string) => ["analysis-gaps", code, "list", q] as const,
  impact: (code: string, t: ImpactTarget) => ["analysis-gaps", code, "impact", t.kind, t.id] as const,
  origins: (code: string) => ["analysis-gaps", code, "origins"] as const,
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

  origins: (code: string) => api<OriginsResponse>(`${P(code)}/source-origins`),
  createOrigin: (code: string, body: { label: string; basis?: string; review_status?: OriginStatus; item_ids: number[] }) =>
    api<OriginGroup>(`${P(code)}/source-origins`, json("POST", body)),
  updateOrigin: (
    code: string,
    localId: string,
    body: { revision: number; label?: string; basis?: string; review_status?: OriginStatus },
  ) => api<OriginGroup>(`${P(code)}/source-origins/${encodeURIComponent(localId)}`, json("PATCH", body)),
  deleteOrigin: (code: string, localId: string) => del(`${P(code)}/source-origins/${encodeURIComponent(localId)}`),
  addMember: (code: string, localId: string, body: { item_id: number; note?: string }) =>
    api<OriginGroup>(`${P(code)}/source-origins/${encodeURIComponent(localId)}/members`, json("POST", body)),
  removeMember: (code: string, memberId: number) => del(`${P(code)}/source-origin-members/${memberId}`),
};

/** Plain labels for every gap type (the server sends `type_label` on rows; these cover counts without rows). */
export const GAP_TYPE_LABELS: Record<GapType, string> = {
  unsupported_premise: "Required premise has no supporting source",
  contested_premise: "Premise is challenged",
  unsupported_element: "Element has no recorded proposition",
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
  { value: "tasked", label: "With an open task", hint: "An open task exists for the gap" },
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
