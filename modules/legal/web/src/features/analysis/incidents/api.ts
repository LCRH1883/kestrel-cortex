// Types and calls for the incident workspace: server/analysis/api_writes.py (incident CRUD and
// membership, event relations), api_timeline.py::incident_find, and chronology's claim-link endpoint.
// The enriched detail keys (span, sections, participants, issues, sources, relations) are optional here so the page
// still works against an older server: missing sections are rebuilt from `members`.

import { dateText } from "@caseorg/core-web/features/chronology/eventDates";
import { api, ApiError } from "@caseorg/api-client/api";
import type { ChronEvent, ClaimRole, Precision, Timeline } from "@caseorg/core-web/features/chronology/types";
import { apiDelete } from "../../claims/legalApi";

export type IncidentRole = "core" | "contributing" | "aftermath" | "competing" | "context";
export type SectionKey = "before" | "during" | "after" | "competing" | "undated";
export type FindKind = "earlier" | "later" | "common";

export const ROLE_OPTIONS: { value: IncidentRole; label: string }[] = [
  { value: "core", label: "Core" },
  { value: "contributing", label: "Contributing condition" },
  { value: "aftermath", label: "Aftermath" },
  { value: "competing", label: "Competing account" },
  { value: "context", label: "Context" },
];
export const roleLabel = (r: string) => ROLE_OPTIONS.find((o) => o.value === r)?.label ?? r;

export const SECTIONS: { key: SectionKey; title: string; hint: string }[] = [
  { key: "before", title: "Before (conditions)", hint: "Contributing conditions and context dated before the first core event." },
  { key: "during", title: "During", hint: "Core events." },
  { key: "after", title: "After (consequences)", hint: "Aftermath and later context. Listed here because of the role given, not as a finding." },
  { key: "competing", title: "Competing accounts", hint: "Other versions of what happened." },
  { key: "undated", title: "Undated context", hint: "No known date, so no place in the order; kept visible here." },
];

export interface IncidentRef {
  id: number;
  local_id: string;
  label: string;
}

export interface MemberEvent {
  id: number;
  description: string;
  date_label: string;
  precision: Precision;
  range_meaning?: "lasted" | "between";
  time?: string | null;
  timezone?: string;
  date_text?: string;
  cases?: string[];
  disputed?: boolean;
  account_count?: number;
  competing_count?: number;
  /** Server's flag: month/year precision or a "between" range. */
  uncertain?: boolean;
  /** Fallback ordering only (not always sent). */
  date_start?: string | null;
}

export interface MemberRow {
  membership_id: number;
  role: IncidentRole;
  role_label: string;
  note: string;
  event: MemberEvent;
}

export interface Participant {
  party: { id: number; name: string };
  roles: string[];
  events: number[];
}

export interface IssueRow {
  claim: string;
  title: string;
  role_label: string;
  events: number[];
}

export interface IncidentSource {
  anchor_id: number;
  label: string;
  version: number;
  page_start: number | null;
  page_end: number | null;
  where?: string;
  quote: string;
  /** A transcript's lines without the file's line numbers, to show instead of `quote`. */
  words?: string;
  events: number[];
  accounts: number;
}

/** A relation row; the server may send it chronology-style (direction/other) or analysis-style (from/to). */
export interface RelationRow {
  id: number;
  kind: string;
  kind_label: string;
  from_event?: { id: number; description: string; date_label: string };
  to_event?: { id: number; description: string; date_label: string };
  event_id?: number;
  direction?: "in" | "out";
  other?: { id: number; description: string; date_label: string };
  explanation?: string;
  review_status?: "proposed" | "reviewed" | "rejected";
  dispute_state?: string;
  proponent?: string | { id: number; name: string; short_name?: string } | null;
}

export interface IncidentSummary {
  id: number;
  local_id: string;
  label: string;
  summary: string;
  parent: IncidentRef | null;
  member_count: number;
  revision: number;
  span?: { date_label: string } | null;
}

export interface IncidentDetail extends IncidentSummary {
  members: { id: number; role: IncidentRole; role_label: string; note: string; event: MemberEvent }[];
  children: IncidentRef[];
  sections?: Record<SectionKey, MemberRow[]>;
  participants?: Participant[];
  issues?: IssueRow[];
  sources?: IncidentSource[];
  relations?: RelationRow[];
}

export interface FindEventRow {
  type?: "event" | "account";
  /** For an account row, the member event it describes. */
  event?: MemberEvent & { accounts?: number };
  membership_id?: number;
  account?: {
    id: number;
    event_id?: number;
    date_label?: string;
    recorded_on?: string | null;
    party?: { id: number; name: string } | null;
    relation_label?: string;
    source_text?: string;
    wording?: string;
    source?: { anchor_id: number; label: string; version: number; page_start: number | null; where?: string } | null;
  };
  why: string[];
  suggested_role?: IncidentRole | null;
}

export interface FindCommonRow {
  incident: { id: number; local_id: string; label: string; case: string };
  shared: { anchor_id: number; label: string; version?: number; pages?: string }[];
  why?: string[];
  map_href: string;
}

export interface FindResult {
  kind: FindKind;
  rows: (FindEventRow | FindCommonRow)[];
  truncated?: boolean;
  message?: string | null;
}

export const isCommon = (r: FindEventRow | FindCommonRow): r is FindCommonRow => "incident" in r;

const json = (method: string, body: unknown): RequestInit => ({ method, body: JSON.stringify(body) });
const base = (code: string) => `proceedings/${code}/analysis/incidents`;
const one = (code: string, localId: string) => `${base(code)}/${encodeURIComponent(localId)}`;

function list<T>(data: unknown, keys = ["results", "rows", "items"]): T[] {
  if (Array.isArray(data)) return data as T[];
  if (data && typeof data === "object") {
    for (const k of keys) {
      const v = (data as Record<string, unknown>)[k];
      if (Array.isArray(v)) return v as T[];
    }
  }
  return [];
}

export interface ClaimOption {
  local_id: string;
  title: string;
}

export const incidentApi = {
  list: async (code: string) => list<IncidentSummary>(await api<unknown>(base(code))),
  detail: (code: string, localId: string) => api<IncidentDetail>(one(code, localId)),
  create: (code: string, body: { label: string; summary?: string; parent?: string | null }) =>
    api<IncidentDetail>(base(code), json("POST", body)),
  update: (code: string, localId: string, body: { revision: number; label?: string; summary?: string; parent?: string | null }) =>
    api<IncidentDetail>(one(code, localId), json("PATCH", body)),
  remove: (code: string, localId: string) => apiDelete(one(code, localId)),
  addMember: (code: string, localId: string, body: { event_id: number; role: IncidentRole; note?: string }) =>
    api<unknown>(`${one(code, localId)}/events`, json("POST", body)),
  updateMember: (code: string, localId: string, membershipId: number, body: { role?: IncidentRole; note?: string }) =>
    api<unknown>(`${one(code, localId)}/events/${membershipId}`, json("PATCH", body)),
  removeMember: (code: string, localId: string, membershipId: number) =>
    apiDelete(`${one(code, localId)}/events/${membershipId}`),
  find: async (code: string, localId: string, kind: FindKind, compare: string[] = [], mode?: string): Promise<FindResult> => {
    const q = new URLSearchParams({ kind });
    compare.forEach((c) => q.append("compare", c));
    if (mode === "strict") q.set("mode", "strict");
    const data = await api<unknown>(`${one(code, localId)}/find?${q}`);
    const obj = (data && typeof data === "object" && !Array.isArray(data) ? data : {}) as Partial<FindResult> & Record<string, unknown>;
    return {
      kind,
      rows: list(data, ["rows", "results", "items", "incidents", "events", "accounts"]),
      truncated: !!obj.truncated,
      message: (obj.message as string | null | undefined) ?? null,
    };
  },
  /** Analysis-style relation (POST analysis/event-relations); it starts "proposed". */
  createRelation: (
    code: string,
    body: {
      from_event: number;
      to_event: number;
      kind: "precedes" | "contributed_to" | "alternative_explanation";
      proponent_id?: number | null;
      explanation?: string;
      sources?: { anchor_id: number; direction: "supports" }[];
    },
  ) => api<RelationRow>(`proceedings/${code}/analysis/event-relations`, json("POST", { ...body, this_case_only: true })),
  relations: async (code: string) => list<RelationRow>(await api<unknown>(`proceedings/${code}/analysis/event-relations`)),
  linkClaim: (code: string, eventId: number, claim: string, role: ClaimRole) =>
    api<ChronEvent>(`proceedings/${code}/events/${eventId}/claims`, json("POST", { claim, role })),
  event: (code: string, eventId: number) => api<ChronEvent>(`proceedings/${code}/events/${eventId}`),
  chronology: (code: string) => api<Timeline>(`proceedings/${code}/chronology`),
  claims: async (code: string) => list<ClaimOption>(await api<unknown>(`proceedings/${code}/claims`)),
};

/** Plain message for a failed write; a 409 on a revisioned record means someone else changed it. */
export function writeError(e: unknown): string {
  if (e instanceof ApiError && e.status === 409) return e.message || "This record changed since you opened it. Reload and try again.";
  return e instanceof Error ? e.message : String(e);
}

// ---- dates: never show an invented day or time ----

const PRECISION_TEXT: Record<string, string> = {
  month: "month precision",
  year: "year precision",
  unknown: "date unknown",
};

/** The date as recorded, plus words for what is uncertain about it (never colour alone). */
export function dateParts(e: Pick<MemberEvent, "date_label" | "precision" | "range_meaning" | "time" | "timezone" | "date_text" | "uncertain">) {
  const label = e.date_label ? dateText(e.date_label) : "Date unknown";
  const notes: string[] = [];
  if (e.precision === "month" || e.precision === "year") notes.push(PRECISION_TEXT[e.precision]);
  else if (e.precision === "unknown" && !/unknown|undated/i.test(label)) notes.push(PRECISION_TEXT.unknown);
  if (e.range_meaning === "between" && !/^between/i.test(label)) notes.push("at some point in this range");
  if (e.time && e.precision === "day" && !label.includes(e.time)) {
    notes.push(`${e.time}${e.timezone ? ` (${e.timezone})` : ""}`);
  }
  return {
    label,
    notes,
    worded: e.date_text ? `worded “${e.date_text}”` : "",
    uncertain: !!e.uncertain || e.precision === "month" || e.precision === "year" || e.precision === "unknown" || e.range_meaning === "between",
  };
}

// ---- fallback: rebuild sections from members when the server has not sent them ----

export function sectionsOf(detail: IncidentDetail): Record<SectionKey, MemberRow[]> {
  if (detail.sections) {
    const s = detail.sections;
    return { before: s.before ?? [], during: s.during ?? [], after: s.after ?? [], competing: s.competing ?? [], undated: s.undated ?? [] };
  }
  const rows: MemberRow[] = detail.members.map((m) => ({
    membership_id: m.id,
    role: m.role,
    role_label: m.role_label,
    note: m.note,
    event: m.event,
  }));
  const out: Record<SectionKey, MemberRow[]> = { before: [], during: [], after: [], competing: [], undated: [] };
  // Members arrive in date order; the first core member splits "before" from "after" for context rows.
  const firstCore = rows.findIndex((r) => r.role === "core" && r.event.precision !== "unknown");
  rows.forEach((r, i) => {
    if (r.event.precision === "unknown") out.undated.push(r);
    else if (r.role === "core") out.during.push(r);
    else if (r.role === "competing") out.competing.push(r);
    else if (r.role === "contributing") out.before.push(r);
    else if (r.role === "aftermath") out.after.push(r);
    else if (firstCore >= 0 && i < firstCore) out.before.push(r);
    else out.after.push(r);
  });
  return out;
}

export function allMembers(sections: Record<SectionKey, MemberRow[]>): MemberRow[] {
  return [...sections.before, ...sections.during, ...sections.after, ...sections.competing, ...sections.undated];
}

/** Earliest → latest core date, as labels (precision-honest: each end keeps its own label). */
export function spanLabel(detail: IncidentDetail, sections: Record<SectionKey, MemberRow[]>): string | null {
  if (detail.span !== undefined) return detail.span?.date_label ? dateText(detail.span.date_label) : null;
  const core = sections.during;
  if (!core.length) return null;
  const first = dateText(core[0].event.date_label);
  const last = dateText(core[core.length - 1].event.date_label);
  return first === last ? first : `${first} to ${last}`;
}

export function proponentName(p: RelationRow["proponent"]): string | null {
  if (!p) return null;
  return typeof p === "string" ? p : p.short_name || p.name;
}
