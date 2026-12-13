/** Types and pure helpers for reviewing names and dates found in documents (M3). */

export type MentionGroupKind = "person" | "shared" | "excluded" | "date" | "ambiguous_date" | "unread";
export type MentionStatus = "pending" | "excluded" | "changed" | "decided" | "open" | "unread";
export type MentionStatusFilter = "pending" | "changed" | "excluded" | "decided" | "open" | "unread" | "all";
export type MentionKind = "name" | "date" | "unread";

export interface MentionPerson {
  id: number;
  name: string;
  role_label?: string;
}

export interface MentionGroup {
  key: string;
  kind: MentionGroupKind;
  people: MentionPerson[];
  total: number;
  pending: number;
}

export interface MentionSource {
  item: number;
  label: string;
  version: number;
  page: number | null;
  block_key: string;
  locator: string;
}

export interface MentionSnippet {
  before: string;
  text: string;
  after: string;
}

export interface MentionDecisionData {
  id: number;
  outcome: string;
  outcome_label: string;
  person: MentionPerson | null;
  reading: string;
  anchor: number;
  reviewer: string | null;
  reviewed_at: string;
}

export interface MentionRowData {
  id: number;
  kind: MentionKind;
  group: string;
  status: MentionStatus;
  segment: string;
  role: string;
  source: MentionSource;
  start: number;
  end: number;
  written: string;
  snippet: MentionSnippet;
  candidates: MentionPerson[];
  excluded: MentionPerson[];
  readings: string[];
  precision: string;
  reason: string;
  decision: MentionDecisionData | null;
  open: MentionDecisionData | null;
  seen_before: boolean;
}

export interface MentionPageData {
  rows: MentionRowData[];
  next: number | null;
}

export interface NextMentionData {
  group: string;
  mention: MentionRowData;
}

export interface MentionJobSource {
  id: number;
  operation?: string;
  label: string;
  version: number;
  kind: string;
  state: string;
  stale: boolean;
  processed: number;
  reason: string;
  reason_code?: string;
  can_retry?: boolean;
  generation: number | null;
  names_changed?: boolean;
  flags: { label: string }[];
  review?: { total: number; reviewed: number; names?: number; dates?: number; unread?: number } | null;
}

export interface MentionJob {
  id: string;
  state: string;
  created: string;
  needs_review: boolean;
  sources: MentionJobSource[];
}

export const STATEMENT_KINDS = ["pdf", "csv", "xlsx"] as const;
export const MENTION_KINDS = ["pdf", "docx", "html", "markdown", "email"] as const;
export const ACTIVE_JOB_STATES = ["queued", "running", "waiting"] as const;

export const STATUS_FILTER_OPTIONS: { value: MentionStatusFilter; label: string }[] = [
  { value: "pending", label: "To review" },
  { value: "changed", label: "Changed" },
  { value: "excluded", label: "No one offered" },
  { value: "open", label: "Decide later" },
  { value: "decided", label: "Decided" },
  { value: "unread", label: "Not read" },
  { value: "all", label: "All rows" },
];

export function supportsOperation(rows: { version?: { kind?: string } | null }[], kinds: readonly string[]): boolean {
  return rows.length > 0 && rows.length <= 100 && rows.every((r) => kinds.includes(r.version?.kind ?? ""));
}

export function isActiveJob(job?: { state: string }): boolean {
  return !!job && (ACTIVE_JOB_STATES as readonly string[]).includes(job.state);
}

export function isPendingStatus(status: MentionStatus): boolean {
  return status === "pending" || status === "excluded" || status === "changed";
}

export function groupLabel(group: MentionGroup): string {
  if (group.kind === "person") return group.people[0]?.name || "Person";
  if (group.kind === "shared") {
    return group.people.length ? `Shared name (${group.people.map((p) => p.name).join(" / ")})` : "Shared name";
  }
  if (group.kind === "excluded") return "No one offered";
  if (group.kind === "date") return "Dates";
  if (group.kind === "ambiguous_date") return "Ambiguous dates";
  return "Not read";
}

export function groupSecondary(group: MentionGroup): string {
  if (group.kind === "unread") return `${group.total} ${group.total === 1 ? "block" : "blocks"}`;
  const counts = `${group.pending} to review · ${group.total} total`;
  if (group.kind === "person" && group.people[0]?.role_label) {
    return `${group.people[0].role_label} · ${counts}`;
  }
  return counts;
}

export function statusLabel(status: MentionStatus): string {
  switch (status) {
    case "pending": return "To review";
    case "changed": return "Changed";
    case "excluded": return "No one offered";
    case "decided": return "Decided";
    case "open": return "Decide later";
    case "unread": return "Not read";
  }
}

export function segmentLabel(segment: string): string {
  switch (segment) {
    case "header": return "Email header";
    case "body": return "Email body";
    case "quote": return "Quoted email";
    case "signature": return "Email signature";
    default: return "";
  }
}

export function precisionLabel(precision: string): string {
  switch (precision) {
    case "day": return "Exact day";
    case "month": return "Year and month";
    case "day without year": return "Month and day (no year)";
    default: return precision;
  }
}

export function unreadReasonLabel(reason: string): string {
  switch (reason) {
    case "no_locator": return "This section has no fixed reference for a citation.";
    case "not_nfc": return "This text uses unnormalized characters and was skipped so citations stay exact.";
    case "too_long": return "This section exceeded the scan length limit.";
    case "long_match": return "A matched phrase exceeded the length limit.";
    default: return "This text could not be scanned reliably.";
  }
}

export function mentionLocation(source: MentionSource): string {
  if (source.page != null) return `Page ${source.page}`;
  if (source.block_key) return `Section ${source.block_key}`;
  return source.locator;
}

export function personUrl(code: string, partyId: number): string {
  return `/c/${encodeURIComponent(code)}/people?person=${partyId}`;
}

export function isBulkEligible(row: MentionRowData, partyId: number): boolean {
  return row.kind === "name" && isPendingStatus(row.status) && row.candidates.length === 1 && row.candidates[0].id === partyId;
}

export function bulkPartyForGroup(group: MentionGroup | undefined, rows: MentionRowData[]): MentionPerson | null {
  if (!group || group.kind !== "person" || group.people.length !== 1) return null;
  const party = group.people[0];
  return rows.some((r) => isBulkEligible(r, party.id)) ? party : null;
}

export function allowedNeverMatch(
  row: MentionRowData,
  action: "link" | "none_of_them",
  chosenParty: number | null,
): MentionPerson[] {
  if (row.kind !== "name") return [];
  return row.candidates.filter((c) => action !== "link" || c.id !== chosenParty);
}

/** Build URL search params for the Names and dates screen. Never include written names. */
export function mentionUrlParams(state: {
  job?: string;
  group?: string;
  status?: string;
  source?: string;
  cursor?: string;
  row?: string;
}): Record<string, string> {
  const out: Record<string, string> = { view: "names" };
  if (state.job) out.job = state.job;
  if (state.group) out.group = state.group;
  if (state.status && state.status !== "pending") out.status = state.status;
  if (state.source) out.source = state.source;
  if (state.cursor && state.cursor !== "0") out.cursor = state.cursor;
  if (state.row) out.row = state.row;
  return out;
}

export function pendingTotal(groups: MentionGroup[]): number {
  return groups.reduce((sum, g) => sum + g.pending, 0);
}
