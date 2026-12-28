// Types mirroring server/search/service.py.
import { api } from "@caseorg/api-client/api";

export type SearchMode = "auto" | "exact" | "literal" | "text" | "fuzzy" | "semantic" | "hybrid";
export type ResultKind =
  | "evidence_passage"
  | "evidence_item"
  | "binder_location"
  | "claim"
  | "pleading_paragraph"
  | "draft"
  | "proceeding"
  // Kinds added by registered providers (server/search/providers.py), e.g. authority, argument, chronology.
  | (string & {});

export interface BinderChip {
  binder?: string;
  edition?: number;
  volume?: number;
  tab?: string;
  leaf?: number;
  printed_label?: string;
  frozen?: boolean;
  source_page?: number;
  passage?: boolean;
}

export interface SearchResult {
  kind: ResultKind;
  key: string;
  label?: string | null;
  title?: string;
  /** Where a passage or file is kept: "" for evidence, or an area such as "correspondence". */
  area?: string;
  excerpt: string;
  highlights: [number, number][];
  match: string[];
  url: string;
  // passages / evidence
  source_id?: string;
  version?: number | null;
  page?: number | null;
  origin?: string;
  origin_label?: string;
  locator?: { kind: string; page: number | null; block_id?: number; start?: number; end?: number; label?: string };
  quote?: string;
  binder_locations?: BinderChip[];
  aliases?: string[];
  case_label?: string | null;
  interpretation?: string;
  filename?: string;
  // claims / pleadings
  local_id?: string;
  pleaded_at?: string | null;
  doc_type?: string;
  is_current?: boolean;
  claim_local_id?: string | null;
  // drafts
  id?: number | string;
  head_revision?: number;
  updated_at?: string;
  format?: "markdown" | "docx";
  /** "source-linked" = every quotation still verbatim; "source-linked, edited" = a quotation was changed. */
  source_state?: "" | "source-linked" | "source-linked, edited";
  link_count?: number;
  edited_count?: number;
  /** Why a typed filter found it, e.g. "Contradicts A1" or "Counterexample in PAT-1". */
  filter_note?: string;
  // provider hits
  snippet?: string;
  score?: number;
}

export interface Coverage {
  visible_versions: number;
  searchable_versions: number;
  processing: number;
  failed: number;
  not_searchable: number;
  processing_labels: string[];
  failed_labels: string[];
}

export interface SearchResponse {
  query: string;
  mode: SearchMode;
  effective_modes: string[];
  proceeding: string;
  include_notes: boolean;
  resolver: { kind: string; interpretation: string | null; message: string | null; query: string } | null;
  results: SearchResult[];
  total: number;
  counts: Partial<Record<ResultKind, number>>;
  /** How many of the passages and files are letters or emails, e.g. {"evidence_passage.correspondence": 3}. */
  place_counts?: Partial<Record<string, number>>;
  offset: number;
  limit: number;
  page: number;
  has_more: boolean;
  capped: boolean;
  coverage: Coverage;
  meaning_index?: MeaningCoverage;
  /** Provider kinds that failed during this search (their results are missing). */
  provider_errors?: string[];
}

export type MeaningCoverage = { indexed: number; eligible: number; capped: boolean; partial: boolean };
type MeaningStatus = ({ available: true } & MeaningCoverage) | { available: false; detail: string };

export function getMeaningStatus(code: string) {
  return api<MeaningStatus>(`proceedings/${encodeURIComponent(code)}/search/meaning-index`);
}

export function indexMeaningBatch(code: string, signal: AbortSignal) {
  return api<MeaningCoverage & { available: true; added: number }>(
    `proceedings/${encodeURIComponent(code)}/search/meaning-index`, { method: "POST", signal },
  );
}

export interface BlockText {
  id: number;
  text: string;
  origin: string;
  page: number | null;
  label: string;
  version: number;
}

export function getBlockText(code: string, blockId: number) {
  return api<BlockText>(`proceedings/${encodeURIComponent(code)}/blocks/${blockId}`);
}

export function runSearch(
  code: string,
  q: string,
  mode: SearchMode,
  page: number,
  includeNotes: boolean,
  kinds: string[] = [],
) {
  const params = new URLSearchParams({ q, mode, page: String(page), limit: "20" });
  if (!includeNotes) params.set("include_notes", "0");
  if (kinds.length) params.set("kinds", kinds.join(","));
  return api<SearchResponse>(`proceedings/${encodeURIComponent(code)}/search?${params}`);
}
