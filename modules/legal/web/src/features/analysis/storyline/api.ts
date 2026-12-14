// Calls and URL keys for the storyline view and pattern hypotheses (shapes in ./types.ts).
// Endpoints under /api/proceedings/<code>/analysis/: patterns, patterns/<local id>, patterns/<local id>/members,
// pattern-members/<id>, storyline.

import { api, ApiError } from "@caseorg/api-client/api";
import type { TimelineItem } from "../timeline/api";
import type {
  MemberRelation,
  PatternDetail,
  PatternMemberRow,
  PatternStatus,
  PatternSummary,
  StorylineFocus,
  StorylineItem,
  StorylineResponse,
} from "./types";

export interface StorylineRequest {
  focusKind?: StorylineFocus;
  /** party id, incident local id or pattern local id */
  focusId?: string;
  compare: string[];
  mode: "union" | "strict";
  from?: string;
  to?: string;
}

const ISO = /^\d{4}-\d{2}-\d{2}$/;
const KINDS: StorylineFocus[] = ["party", "incident", "pattern"];

/** ?focus=party:<id>|incident:<local id>|pattern:<local id>&compare=&mode=&from=&to= */
export function readStorylineRequest(params: URLSearchParams): StorylineRequest {
  const raw = params.get("focus") ?? "";
  const at = raw.indexOf(":");
  const kind = at > 0 ? (raw.slice(0, at) as StorylineFocus) : undefined;
  const id = at > 0 ? raw.slice(at + 1) : "";
  const from = params.get("from") ?? "";
  const to = params.get("to") ?? "";
  return {
    focusKind: kind && KINDS.includes(kind) ? kind : undefined,
    focusId: kind && KINDS.includes(kind) && id ? id : undefined,
    compare: params
      .getAll("compare")
      .flatMap((c) => c.split(","))
      .filter(Boolean),
    mode: params.get("mode") === "strict" ? "strict" : "union",
    from: ISO.test(from) ? from : undefined,
    to: ISO.test(to) ? to : undefined,
  };
}

export function focusParam(kind: StorylineFocus, id: string): string {
  return `${kind}:${id}`;
}

export function storylineSearch(req: StorylineRequest): string {
  const q = new URLSearchParams();
  if (req.focusKind && req.focusId) q.set("focus", focusParam(req.focusKind, req.focusId));
  req.compare.forEach((c) => q.append("compare", c));
  q.set("mode", req.mode);
  if (req.from) q.set("from", req.from);
  if (req.to) q.set("to", req.to);
  return q.toString();
}

export const RELATIONS: { value: MemberRelation; label: string }[] = [
  { value: "reviewed", label: "Reviewed instance" },
  { value: "candidate", label: "Candidate instance" },
  { value: "counterexample", label: "Counterexample" },
  { value: "context", label: "Context" },
];

export const STATUSES: { value: PatternStatus; label: string }[] = [
  { value: "proposed", label: "Proposed" },
  { value: "under_review", label: "Under review" },
  { value: "reviewed", label: "Reviewed" },
  { value: "set_aside", label: "Set aside" },
];

export const FOCUS_KINDS: { value: StorylineFocus; label: string }[] = [
  { value: "party", label: "Person or organisation" },
  { value: "incident", label: "Incident" },
  { value: "pattern", label: "Pattern" },
];

/** "2 reviewed · 1 candidate · 1 counterexample" in a fixed order; nothing for zero. */
export function countsText(counts: PatternSummary["counts"]): string {
  const words: Record<MemberRelation, [string, string]> = {
    reviewed: ["reviewed instance", "reviewed instances"],
    candidate: ["candidate", "candidates"],
    counterexample: ["counterexample", "counterexamples"],
    context: ["context item", "context items"],
  };
  const parts = (["reviewed", "candidate", "counterexample", "context"] as MemberRelation[])
    .filter((r) => (counts[r] ?? 0) > 0)
    .map((r) => `${counts[r]} ${words[r][counts[r] === 1 ? 0 : 1]}`);
  return parts.length ? parts.join(" · ") : "No members yet";
}

/** A storyline item in the timeline's item shape, so the timeline helpers (tags, rows, inspector) apply unchanged. */
export function asTimelineItem(it: StorylineItem): TimelineItem {
  const precision = (it.precision || "day") as TimelineItem["precision"];
  return {
    id: it.id,
    type: "event",
    event_id: it.event_id,
    account_id: null,
    group: it.lane,
    label: it.label,
    start: it.start || null,
    end: it.end,
    display: it.display,
    precision,
    range_meaning: it.range_meaning ?? (it.uncertain && /between/i.test(it.date_label) ? "between" : null),
    time: it.time ?? null,
    timezone: it.timezone ?? "",
    date_text: it.date_text ?? "",
    date_label: it.date_label,
    uncertain: it.uncertain,
    cases: it.cases,
    disputed: it.disputed,
    competing_count: 0,
    account_count: 0,
    describes: null,
    role_label: it.role || null,
  };
}

/** Plain-text date tag for an uncertain storyline item (never shown by hatching alone). */
export function uncertainText(it: StorylineItem): string | null {
  if (!it.uncertain && it.precision !== "month" && it.precision !== "year") return null;
  if (it.range_meaning === "between" || /between/i.test(it.date_label)) return "between";
  if (it.precision === "month") return "month";
  if (it.precision === "year") return "year";
  if (it.precision === "unknown") return "undated";
  return "approximate";
}

export function writeError(e: unknown): string {
  if (e instanceof ApiError && e.status === 409 && e.data?.code === "stale_revision")
    return "This pattern changed since you opened it. It has been reloaded; check it and try again.";
  if (e instanceof ApiError && e.data?.errors && typeof e.data.errors === "object") {
    const errs = Object.entries(e.data.errors as Record<string, unknown>)
      .map(([k, v]) => `${k}: ${Array.isArray(v) ? v.join(" ") : String(v)}`)
      .join("; ");
    return `${e.message} ${errs}`.trim();
  }
  return e instanceof Error ? e.message : String(e);
}

export const isStale = (e: unknown) => e instanceof ApiError && e.status === 409;

/** DELETE may answer 204 with no body; api() reads JSON, so tolerate an empty reply. */
async function del<T>(path: string, body?: unknown): Promise<T | null> {
  try {
    return await api<T>(path, {
      method: "DELETE",
      ...(body ? { body: JSON.stringify(body) } : {}),
    });
  } catch (e) {
    if (e instanceof SyntaxError) return null;
    throw e;
  }
}

const base = (code: string) => `proceedings/${code}/analysis`;
const list = <T>(d: T[] | { results: T[] }) => (Array.isArray(d) ? d : d.results);

export interface PatternFields {
  label: string;
  proposition: string;
  criteria: string;
  rationale: string;
}

export interface MemberIn {
  event_id?: number;
  incident?: string;
  relation: MemberRelation;
  explanation: string;
  anchor_id?: number | null;
}

export const storylineApi = {
  storyline: (code: string, req: StorylineRequest) => api<StorylineResponse>(`${base(code)}/storyline?${storylineSearch(req)}`),
  patterns: async (code: string) => list(await api<PatternSummary[] | { results: PatternSummary[] }>(`${base(code)}/patterns`)),
  pattern: (code: string, localId: string) => api<PatternDetail>(`${base(code)}/patterns/${encodeURIComponent(localId)}`),
  createPattern: (code: string, body: PatternFields) =>
    api<PatternDetail>(`${base(code)}/patterns`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  updatePattern: (code: string, localId: string, body: Partial<PatternFields> & { status?: PatternStatus; revision: number }) =>
    api<PatternDetail>(`${base(code)}/patterns/${encodeURIComponent(localId)}`, { method: "PATCH", body: JSON.stringify(body) }),
  /** 204; members go with it, the records they point at stay. */
  deletePattern: (code: string, localId: string) => del<null>(`${base(code)}/patterns/${encodeURIComponent(localId)}`),
  /** 201 with the new PatternMemberRow (member writes do not change the pattern's revision). */
  addMember: (code: string, localId: string, body: MemberIn) =>
    api<PatternMemberRow>(`${base(code)}/patterns/${encodeURIComponent(localId)}/members`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  updateMember: (code: string, memberId: number, body: Partial<MemberIn>) =>
    api<PatternMemberRow>(`${base(code)}/pattern-members/${memberId}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  /** 204. */
  removeMember: (code: string, memberId: number) => del<null>(`${base(code)}/pattern-members/${memberId}`),
};
