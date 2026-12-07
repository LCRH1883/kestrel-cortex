// Types and calls mirroring server/research (step 2: "Find case law" through A2AJ).
// Every call here sends only what the user typed, the chosen filters, or a citation.

import { api, ApiError } from "@caseorg/api-client/api";
import type { AuthorityDetail } from "../types";

export interface ResearchProvider {
  name: string;
  site: string;
  api: string;
  coverage_note: string;
  privacy_note: string;
}

export interface ResearchSettings {
  a2aj_enabled: boolean;
  /** AI agents may search and read case law too (only while `a2aj_enabled`). Off by default. */
  ai_research_enabled: boolean;
  provider: ResearchProvider;
}

export interface CoverageRow {
  dataset: string;
  name: string;
  earliest: string | null;
  latest: string | null;
  count: number | null;
}

export interface SnippetSegment {
  text: string;
  hit: boolean;
}

export interface ExistingRef {
  id: number;
  citation: string;
}

export interface ResearchHit {
  citation: string;
  citation2: string;
  name: string;
  date: string | null;
  dataset: string;
  court: string;
  url: string;
  canlii_url: string;
  citing_cases_count: number | null;
  snippet: SnippetSegment[];
  existing: ExistingRef | null;
}

export interface ResearchSearchResponse {
  query: string;
  results: ResearchHit[];
}

export interface ResearchDocument {
  citation: string;
  citation2: string;
  name: string;
  date: string | null;
  dataset: string;
  court: string;
  url: string;
  canlii_url: string;
  citing_cases_count: number | null;
  upstream_license: string;
  unofficial: true;
  text: string;
  start: number;
  end: number;
  has_more: boolean;
  existing: ExistingRef | null;
}

export interface SaveResponse {
  authority: AuthorityDetail;
  already_saved: boolean;
  imported_label: string | null;
}

export type SearchType = "full_text" | "name";
export type SortOrder = "default" | "newest_first" | "oldest_first";

export interface SearchParams {
  q: string;
  search_type: SearchType;
  datasets: string[];
  start_date: string;
  end_date: string;
  sort: SortOrder;
}

export const DOC_CHUNK = 20000;

export function getSettings() {
  return api<ResearchSettings>("research/settings");
}

export function setEnabled(a2aj_enabled: boolean) {
  return api<ResearchSettings>("research/settings", { method: "PATCH", body: JSON.stringify({ a2aj_enabled }) });
}

export function setAiResearch(ai_research_enabled: boolean) {
  return api<ResearchSettings>("research/settings", { method: "PATCH", body: JSON.stringify({ ai_research_enabled }) });
}

export function getCoverage() {
  return api<{ results: CoverageRow[] }>("research/coverage?doc_type=cases");
}

export function searchCaseLaw(code: string, p: SearchParams) {
  const s = new URLSearchParams({ q: p.q, search_type: p.search_type, doc_type: "cases", sort: p.sort, lang: "en", size: "20" });
  if (p.datasets.length) s.set("dataset", p.datasets.join(","));
  if (p.start_date) s.set("start_date", p.start_date);
  if (p.end_date) s.set("end_date", p.end_date);
  return api<ResearchSearchResponse>(`proceedings/${code}/research/search?${s}`);
}

export function readDocument(code: string, citation: string, start: number) {
  const s = new URLSearchParams({ citation, doc_type: "cases", lang: "en", start: String(start), length: String(DOC_CHUNK) });
  return api<ResearchDocument>(`proceedings/${code}/research/document?${s}`);
}

export function saveDecision(
  code: string,
  body: { citation: string; case_note?: string; general_notes?: string; import_copy?: boolean },
) {
  return api<SaveResponse>(`proceedings/${code}/research/save`, {
    method: "POST",
    body: JSON.stringify({ doc_type: "cases", ...body }),
  });
}

/** True when the server refused because case-law search is turned off. */
export function isDisabled(e: unknown): boolean {
  return e instanceof ApiError && e.status === 403 && e.data?.code === "research_disabled";
}

/** A plain-language message for an outbound-request error. */
export function researchError(e: unknown): string {
  if (e instanceof ApiError) {
    if (e.status === 429)
      return "Too many case-law requests for now. A2AJ allows a limited number per hour — wait a while and try again.";
    if (e.status === 502)
      return "A2AJ didn't answer properly (it may be busy or offline). Try again in a minute, or search on CanLII.";
    if (e.status === 404) return e.message || "A2AJ has no decision with that citation.";
    if (e.status >= 500)
      return "Something went wrong in the app while doing this. Check your authorities before trying again — it may already be saved.";
    return e.message;
  }
  if (e instanceof TypeError) return "Could not reach the app server. Check your connection and try again.";
  return e instanceof Error ? e.message : String(e);
}

// ---------------------------------------------------------------- AI-proposed authorities (step 4)

export type ProposalStatus = "pending" | "accepted" | "rejected";
export type ProposalFilter = ProposalStatus | "all";

/** A paragraph range the AI suggests, with the proposition it says the range supports. AI-written. */
export interface SuggestedPinpoint {
  start: number | string;
  end: number | string | null;
  proposition: string;
}

export interface Proposal {
  id: number;
  citation: string;
  name: string;
  court: string;
  date: string | null;
  /** The AI's reason. AI-written: shown as such, never as the user's words. */
  why: string;
  suggested_pinpoints: SuggestedPinpoint[];
  claim: { local_id: string; title: string } | null;
  argument: { id: number; title: string } | null;
  status: ProposalStatus;
  provider_name: string;
  model_id: string;
  created_at: string;
  decided_at: string | null;
  authority_id: number | null;
  canlii_url: string;
  official_url: string;
  /** An authority already saved with this citation. */
  existing: ExistingRef | null;
}

export interface AcceptBody {
  /** Indexes into `suggested_pinpoints` to keep. */
  pinpoints: number[];
  case_note?: string;
  general_notes?: string;
  import_copy?: boolean;
  /** Pin the kept pinpoints to the proposal's claim or argument. */
  attach?: boolean;
}

export function listProposals(code: string, status: ProposalFilter) {
  return api<{ results: Proposal[] }>(`proceedings/${code}/research/proposals?status=${status}`);
}

export function proposalCount(code: string) {
  return api<{ pending: number }>(`proceedings/${code}/research/proposals/count`);
}

export function acceptProposal(code: string, id: number, body: AcceptBody) {
  return api<{ proposal: Proposal; authority: AuthorityDetail }>(`proceedings/${code}/research/proposals/${id}/accept`, {
    method: "POST",
    body: JSON.stringify(body),
  });
}

export function rejectProposal(code: string, id: number, reason: string) {
  return api<{ proposal: Proposal }>(`proceedings/${code}/research/proposals/${id}/reject`, {
    method: "POST",
    body: JSON.stringify(reason ? { reason } : {}),
  });
}

/** "para 12", "paras 12–14". */
export function pinpointLabel(p: SuggestedPinpoint) {
  const end = p.end != null && p.end !== "" && String(p.end) !== String(p.start) ? p.end : null;
  return end != null ? `paras ${p.start}–${end}` : `para ${p.start}`;
}
