// Documents, paragraphs and allegations as they stood on a chosen day.
import type { ParagraphMappingKind } from "./comparisonTypes";
import type { ParagraphResponseRow } from "./paragraphTypes";
import type { ProceduralEventRow, RegisterFilers, RegisterVersion } from "./registerTypes";

export interface ReconstructedClaimLink {
  link_id: number;
  id: number;
  claim_id: number;
  local_id: string;
  title: string;
  current_status: string;
  current_status_label: string;
  role: string;
  role_label: string;
  note: string;
}

export interface ReconstructedResponseRow extends ParagraphResponseRow {
  responding_family_id: number | null;
  responding_version_id: number | null;
  responding_version_number: number | null;
  responding_version_date: string | null;
  effective_as_of: boolean;
  post_dated: boolean;
  responding_date_unknown: boolean;
}

export interface ReconstructedParagraphMappingRef {
  mapping_id: number;
  kind: ParagraphMappingKind;
  kind_label: string;
  from_version_id: number;
  from_version_number: number;
  from_version_date: string | null;
  old_paragraph_id: number | null;
  old_paragraph_label: string | null;
  old_paragraph_part: string;
  to_version_id: number;
  to_version_number: number;
  to_version_date: string | null;
  to_version_status: string;
  new_paragraph_id: number | null;
  new_paragraph_label: string | null;
  new_paragraph_part: string;
  carry_links: boolean;
  summary: string;
}

export interface ReconstructedParagraphImpact {
  fact: string;
  uses: number;
  frozen_editions: number;
}

export interface ReconstructedParagraph {
  id: number;
  part: string;
  kind: "paragraph" | "heading";
  level: number;
  label: string;
  locator: string;
  order: number;
  text: string;
  corrected_text: string;
  page: number | null;
  page_end: number | null;
  anchor_id: number | null;
  claims: ReconstructedClaimLink[];
  as_of_responses: ReconstructedResponseRow[];
  post_dated_responses: ReconstructedResponseRow[];
  undated_responses: ReconstructedResponseRow[];
  origin_mappings: ReconstructedParagraphMappingRef[];
  subsequent_mappings: ReconstructedParagraphMappingRef[];
  impact: ReconstructedParagraphImpact[];
}

export interface ReconstructedFamilyBase {
  id: number;
  display_label: string;
  official_title: string;
  short_name: string;
  other_names: string[];
  home_class: number;
  home_class_label: string;
  doc_type: {
    id: number;
    code: string;
    name: string;
    form_number: string;
    is_pleading: boolean;
    is_application: boolean;
    is_order: boolean;
  };
  filers: RegisterFilers;
  party: { id: number; name: string; role: string; role_label: string } | null;
  party_group: { id: number; name: string; kind: string } | null;
  filed_by: "" | "us" | "other";
  branch: string;
  branch_label: string;
  related_family: { id: number; display_label: string } | null;
  is_paper_only: boolean;
  events: ProceduralEventRow[];
}

export type DocumentFamilyBranch =
  | "main"
  | "counterclaim"
  | "third_party"
  | "petition"
  | "application"
  | "appeal"
  | "other";

export interface ReconstructedVersionFile {
  id: number;
  evidence_item_id: number;
  evidence_label: string;
  kind: string;
  kind_label: string;
  note: string;
}

export interface ReconstructedOperativeVersion extends RegisterVersion {
  version_files: ReconstructedVersionFile[];
}

export interface ReconstructedRelatedChild {
  id: number;
  display_label: string;
  home_class: number;
  home_class_label: string;
  branch: DocumentFamilyBranch;
  branch_label: string;
  doc_type_code: string;
  doc_type_name: string;
  operative_version_id: number;
  operative_version_number: number;
  operative_version_date: string | null;
}

export interface ReconstructedBranchSummary {
  branch: DocumentFamilyBranch;
  label: string;
  operative_count: number;
  undated_count: number;
  not_yet_existed_count: number;
  legacy_pleading_count: number;
  supports_legacy_pleading_model: boolean;
}

export interface ReconstructedLegacyPleadingParagraph {
  id: number;
  part: string;
  label: string;
  locator: string;
  order: number;
  text: string;
}

export interface ReconstructedLegacyPleading {
  id: number;
  pleading_version_id: number;
  title: string;
  doc_type: string;
  doc_type_label: string;
  branch: DocumentFamilyBranch;
  branch_label: string;
  author: { id: number; name: string; role: string; role_label: string };
  status: "operative";
  filed_on: string | null;
  supersedes_id: number | null;
  version_count_as_of: number;
  later_version_count: number;
  paragraphs: ReconstructedLegacyPleadingParagraph[];
}

export interface ReconstructedUndatedLegacyPleading {
  id: number;
  pleading_version_id: number;
  title: string;
  doc_type: string;
  doc_type_label: string;
  branch: DocumentFamilyBranch;
  branch_label: string;
  author: { id: number; name: string; role: string; role_label: string };
  status: "undated";
  filed_on: null;
  reason: string;
}

export interface ReconstructedOperativeFamily extends ReconstructedFamilyBase {
  status: "operative";
  operative_version: ReconstructedOperativeVersion;
  operative_version_date: string | null;
  related_children_as_of: ReconstructedRelatedChild[];
  version_count_as_of: number;
  total_visible_version_count: number;
  later_version_count: number;
  paragraphs: ReconstructedParagraph[];
  /** Supplements in force on that day, read together with the version above. */
  supplements_as_of: (RegisterVersion & { version_date: string | null; paragraphs: ReconstructedParagraph[] })[];
}

export interface ReconstructedUndatedFamily extends ReconstructedFamilyBase {
  status: "undated" | "history_unknown" | "ended";
  history_unknown: boolean;
  reason: string;
  operative_version: null;
  versions: RegisterVersion[];
}

export interface ReconstructedNotYetExistedFamily extends ReconstructedFamilyBase {
  status: "not_yet_existed";
  earliest_known_date: string | null;
  reason: string;
  operative_version: null;
}

export type ReconstructedFamilyEntry =
  | ReconstructedOperativeFamily
  | ReconstructedUndatedFamily
  | ReconstructedNotYetExistedFamily;

export interface ReconstructedClaimParagraphRef {
  family_id: number;
  family_label: string;
  version_id: number;
  version_number: number;
  paragraph_id: number;
  part: string;
  label: string;
  locator: string;
  role: string;
  role_label: string;
  note: string;
}

export interface ReconstructedClaimOrphanTransition {
  family_id: number;
  family_label: string;
  from_version_id: number;
  from_version_number: number;
  to_version_id: number;
  to_version_number: number;
  to_version_date: string | null;
  mapping_kinds: ParagraphMappingKind[];
}

export interface ReconstructedClaimAsOf {
  id: number;
  local_id: string;
  title: string;
  current_status: string;
  current_status_label: string;
  later_withdrawn: boolean;
  later_struck?: boolean;
  later_orphaned: boolean;
  later_orphaned_in: ReconstructedClaimOrphanTransition[];
  operative_paragraphs: ReconstructedClaimParagraphRef[];
}
