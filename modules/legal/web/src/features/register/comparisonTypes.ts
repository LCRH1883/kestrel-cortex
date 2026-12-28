// Comparing two versions of a pleading, and the checks that follow from it.
import type { ParagraphMarks } from "./paragraphTypes";
import type { RegisterFamilyDetail } from "./registerTypes";

export type ParagraphMappingKind =
  | "unchanged"
  | "renumbered"
  | "changed"
  | "added"
  | "removed"
  | "split"
  | "merged"
  | "uncertain";

export type ParagraphMappingStatus = "proposed" | "confirmed" | "dismissed";

export interface CompareParagraphSummary {
  impact?: Array<{ fact: string; uses: number; frozen_editions: number }>;
  id: number;
  part: string;
  paragraph_number: string;
  text: string;
  /** What the PDF prints struck out and underlined in it. */
  marks?: ParagraphMarks | null;
  page_label: string;
  claim_links?: Array<{ id: number; claim_id: number; local_id?: string; claim_local_id?: string; title?: string; role: string }>;
  response_count?: number;
  facts?: LinkRef[];
  responses?: ResponseRef[];
}

/** An allegation or fact on a pleading paragraph. */
export interface LinkRef {
  id: number;
  local_id: string;
  title: string;
}

/** One party's answer to a pleading paragraph. */
export interface ResponseRef {
  id: number;
  party_id: number;
  title: string;
  stance: string;
  stance_label: string;
}

export interface LinksLeftBehind {
  claims: LinkRef[];
  facts: LinkRef[];
  responses: ResponseRef[];
}

export interface RelinkOptions {
  left: LinksLeftBehind;
  targets: Array<{ id: number; label: string; text: string; likely: boolean }>;
}

export interface RelinkChoice {
  to_paragraph_id: number;
  claim_ids: number[];
  fact_ids: number[];
  response_ids: number[];
}

export type RemovedAllegationDisposition =
  | "review"
  | "retain_historical"
  | "withdraw_orphaned_claims"
  | "strike_orphaned_claims";

export interface ParagraphMappingItem {
  id: number;
  family_id: number;
  from_version_id: number;
  to_version_id: number;
  old_paragraph_id: number | null;
  new_paragraph_id: number | null;
  old_paragraph: CompareParagraphSummary | null;
  new_paragraph: CompareParagraphSummary | null;
  kind: ParagraphMappingKind;
  status: ParagraphMappingStatus;
  carry_links: boolean;
  summary: string;
  split_targets?: string[];
  merged_from?: string[];
  removed_disposition?: RemovedAllegationDisposition;
  /** The new version's PDF still prints this removed paragraph, struck out. */
  struck_in_pdf?: boolean;
  /** New paragraphs that still carry most of a "removed" one's wording. */
  similar_new?: Array<{ id: number; label: string; text: string }>;
}

export interface ParagraphComparisonVersionInfo {
  id: number;
  version_number: number;
  label: string;
  status: string;
  effective_date: string | null;
}

export interface ParagraphComparisonResponse {
  family_id: number;
  from_version: ParagraphComparisonVersionInfo;
  to_version: ParagraphComparisonVersionInfo;
  mappings: ParagraphMappingItem[];
  can_undo?: boolean;
}

export interface ConfirmParagraphMappingInput {
  id?: number;
  old_paragraph_id: number | null;
  new_paragraph_id: number | null;
  kind: ParagraphMappingKind;
  carry_links: boolean;
  carry_claim_ids?: number[];
  carry_fact_ids?: number[];
  carry_response_ids?: number[];
  removed_disposition?: RemovedAllegationDisposition;
  similar_checked?: boolean;
  summary: string;
}

export interface ConfirmParagraphComparisonPayload {
  from_version_id: number;
  to_version_id: number;
  activate_version?: boolean;
  mappings: ConfirmParagraphMappingInput[];
}

export interface ComparisonPropagationSummary {
  carried_claim_links: number;
  split_groups: Array<{
    old_paragraph_id: number;
    old_label: string;
    target_labels: string[];
    carried_claims: string[];
    orphaned_claims: string[];
  }>;
  removed_paragraphs: Array<{
    old_paragraph_id: number;
    old_label: string;
    orphaned_claims: string[];
    withdrawn_claims: string[];
    retained_elsewhere_claims: string[];
  }>;
  affected_frozen_editions: number;
}

export interface ConfirmParagraphComparisonResponse {
  mappings: ParagraphMappingItem[];
  created_review_items: ReviewQueueItem[];
  propagation?: ComparisonPropagationSummary;
  family: RegisterFamilyDetail;
}

export type ReviewQueueCategory =
  | "allegation"
  | "response"
  | "draft"
  | "application"
  | "binder"
  | "task"
  | "undated"
  | "oral_amendment";

export type ReviewQueueStatus =
  | "open"
  | "confirmed"
  | "relinked"
  | "retained_historical"
  | "deferred";

export interface ReviewQueueItem {
  id: number;
  proceeding_id?: number;
  family_id: number | null;
  family_label: string | null;
  from_version_id: number | null;
  to_version_id: number | null;
  mapping_id: number | null;
  category: ReviewQueueCategory;
  title: string;
  detail: string;
  /** Links still on the earlier paragraph only; null when the check has none to move. */
  left_behind?: LinksLeftBehind | null;
  status: ReviewQueueStatus;
  resolution_note: string;
  created_at: string;
  resolved_at: string | null;
}

export interface ReviewQueueResponse {
  items: ReviewQueueItem[];
  counts: {
    open: number;
    confirmed: number;
    relinked: number;
    retained_historical: number;
    deferred: number;
    by_category: Record<string, number>;
  };
}
