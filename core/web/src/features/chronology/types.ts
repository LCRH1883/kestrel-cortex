// Types and calls mirroring server/chronology (api.py, services.py).

import { api } from "@caseorg/api-client/api";
import type { DateMark, SideMarks } from "./accountMarkWords";
import { appendPartyFilters, type PartySelection } from "@caseorg/ui/parties/api";

export type Precision = "day" | "month" | "year" | "unknown";
export type AccountRelation = "original" | "later_account" | "competing" | "corroborating";
export type ClaimRole = "core" | "earlier_context" | "later_context";

export interface SourceRef {
  anchor_id: number;
  label: string;
  version: number;
  page_start: number | null;
  page_end: number | null;
  /** Where the passage is, for people: "PDF p. 5", "messages 3–5". */
  where?: string;
  quote: string;
  /** A transcript's lines without the file's line numbers, to show instead of `quote`. */
  words?: string;
  /** Present only when the cited evidence use belongs to the proceeding being viewed. */
  use?: { id: number; claim: string | null; target: string; direction: string; explanation: string };
}

export interface Dated {
  precision: Precision;
  date_start: string | null;
  date_end: string | null;
  /** "lasted": an occurrence interval; "between": it happened at some point in the range (an uncertainty bound). */
  range_meaning?: "lasted" | "between";
  /** Local time with recorded seconds when present, only with day precision. */
  time?: string | null;
  /** IANA zone of the recorded time. */
  timezone?: string;
  /** The date exactly as the source words it. */
  date_text?: string;
  /** On, about, before or after the date (single dates only); the label says it in words. */
  date_qualifier?: DateQualifier;
  /** Where an undated row sits among the undated rows. */
  manual_order?: number | null;
  date_label: string;
}

export type DateQualifier = "on" | "about" | "before" | "after";

export const DATE_QUALIFIERS: { value: DateQualifier; label: string }[] = [
  { value: "on", label: "On" },
  { value: "about", label: "About" },
  { value: "before", label: "Before" },
  { value: "after", label: "After" },
];

export interface EventAccount extends Dated {
  id: number;
  relation: AccountRelation;
  relation_label: string;
  party: { id: number; name: string } | null;
  source_text: string;
  differs_from_event: boolean;
  /** This account's date beside the event's. */
  date_mark?: DateMark;
  wording: string;
  recorded_on: string | null;
  this_case_only: boolean;
  source: SourceRef | null;
  notes: string;
  visible_in: string[];
}

export interface ChronEvent extends Dated {
  id: number;
  description: string;
  kind: "core" | "context";
  kind_label: string;
  dated: boolean;
  cases: string[];
  claims: { case: string; claim: string; title: string; role: ClaimRole; role_label: string }[];
  accounts: EventAccount[];
  account_count: number;
  roles: { id: number; party: { id: number; name: string }; role: string; role_label: string; note: string }[];
  relations: {
    id: number;
    kind: string;
    kind_label: string;
    direction: "in" | "out";
    other: { id: number; description: string; date_label: string };
    explanation: string;
    review_status: "proposed" | "reviewed" | "rejected";
    dispute_state: "unknown" | "undisputed" | "disputed";
    /** Who advances it; null = the analyst's own working hypothesis. */
    proponent: string | null;
    /** First source, for screens that show one. */
    source: SourceRef | null;
    sources: (Partial<SourceRef> & { direction: "supports" | "challenges" | "qualifies"; note: string })[];
    visible_in: string[];
  }[];
  disputed: boolean;
  competing_count: number;
  later_account_count: number;
  claim_role?: ClaimRole | null;
  claim_role_label?: string | null;
  tags?: string[];
  notes?: string;
  archived?: boolean;
  archived_at?: string | null;
  /** The event this one was merged into (it is archived). */
  merged_into?: number | null;
  created_at?: string;
}

/** One account of ``party`` against the first person asked for; ``left`` and ``right`` are account ids. */
export interface PersonMark extends SideMarks {
  event: number;
  party: number;
  left: number | null;
  right: number | null;
}

export interface Timeline {
  proceeding: string;
  /** Rows before the grid's own filters ("18 of 212 events"). */
  total?: number;
  cases: string[];
  claim: string | null;
  events: ChronEvent[];
  parties: { id: number; name: string }[];
  /** One per person; `role` is the readable label, `role_code` the role. */
  party_options: PartyChoice[];
  /** Only when asked for with ``marks``. */
  account_marks?: PersonMark[];
}

export const RELATIONS: { value: AccountRelation; label: string }[] = [
  { value: "original", label: "Original record" },
  { value: "later_account", label: "Later account" },
  { value: "competing", label: "Competing version" },
  { value: "corroborating", label: "Corroboration" },
];

export const CLAIM_ROLES: { value: ClaimRole; label: string }[] = [
  { value: "core", label: "Core event" },
  { value: "earlier_context", label: "Earlier context" },
  { value: "later_context", label: "Later context" },
];

export const PRECISIONS: { value: Precision; label: string }[] = [
  { value: "day", label: "Day" },
  { value: "month", label: "Month" },
  { value: "year", label: "Year" },
  { value: "unknown", label: "Unknown" },
];

export type CompareMode = "all" | "strict";

export function timelineUrl(
  code: string,
  opts: {
    claim?: string; party?: number; parties?: PartySelection; compare?: string[]; compareMode?: CompareMode;
    archived?: "hide" | "include" | "only";
  } = {},
) {
  const q = new URLSearchParams();
  if (opts.claim) q.set("claim", opts.claim);
  if (opts.party) q.set("party", String(opts.party));
  appendPartyFilters(q, opts.parties);
  if (opts.compare?.length) q.set("compare", opts.compare.join(","));
  if (opts.compare?.length && opts.compareMode === "strict") q.set("mode", "strict");
  if (opts.archived && opts.archived !== "hide") q.set("archived", opts.archived);
  const s = q.toString();
  return `proceedings/${code}/chronology${s ? `?${s}` : ""}`;
}

export function createEvent(code: string, body: Record<string, unknown>) {
  return api<ChronEvent>(`proceedings/${code}/events`, { method: "POST", body: JSON.stringify(body) });
}

export function addAccount(code: string, eventId: number, body: Record<string, unknown>) {
  return api<ChronEvent>(`proceedings/${code}/events/${eventId}/accounts`, {
    method: "POST",
    body: JSON.stringify(body),
  });
}

/** "2024-10" or "2024" (from month/year inputs) to the ISO date the API expects. */
export function toIsoDate(value: string, precision: Precision): string | null {
  if (!value || precision === "unknown") return null;
  if (precision === "year") return `${value.slice(0, 4)}-01-01`;
  if (precision === "month") return `${value.slice(0, 7)}-01`;
  return value;
}

/** Plain-text state of an event relation (state is never shown by colour alone). */
export function relationState(r: ChronEvent["relations"][number]): string {
  return [
    r.proponent ? `per ${r.proponent}` : null,
    r.review_status === "reviewed" ? "reviewed" : r.review_status === "rejected" ? "rejected" : "proposed",
    r.dispute_state === "disputed" ? "disputed" : null,
  ]
    .filter(Boolean)
    .join(" · ");
}

/** A person who is a party (or witness) in the case, for "Asserted by" and event roles. */
export interface PartyChoice {
  id: number;
  name: string;
  short_name?: string;
  role: string;
  role_code?: string;
  status?: string;
}

/** "PDF p. 5", "messages 3–5"…: the server's wording, else the page. */
export const sourceWhere = (s: Pick<SourceRef, "where" | "page_start">) => s.where || (s.page_start ? `p. ${s.page_start}` : "");

/** Why an event reads "Disputed": a version a person marked, or dates that cannot both be right. */
export function disputedText(e: ChronEvent) {
  return e.competing_count > 0
    ? `Competing version${e.competing_count > 1 ? "s" : ""}`
    : "Accounts give different dates";
}
