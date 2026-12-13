export interface DocumentTypeOption {
  id: number;
  code: string;
  name: string;
  home_class: number;
  home_class_label: string;
  form_number: string;
  rule_reference?: string;
  description?: string;
  aliases: string[];
  default_route: string;
  is_pleading: boolean;
  is_application: boolean;
  is_order: boolean;
  is_custom: boolean;
}

export type DocumentTypeItem = DocumentTypeOption;

export interface CreateDocumentTypePayload {
  name: string;
  doc_class: string;
  form_number?: string;
  rule_reference?: string;
  aliases?: string[];
  description?: string;
  code?: string;
}

export type SuggestedResponseStance =
  | "admits"
  | "denies"
  | "partly"
  | "no_knowledge"
  | "consents"
  | "opposes"
  | "no_position";

export interface MatchSuggestion {
  kind: "claim_link" | "response_match";
  source_version_id: number;
  source_version_number: number;
  source_paragraph_id: number;
  source_paragraph_label: string;
  quoted_passage: string;
  extraction_method: string;
  confidence: "high" | "medium";
  reason: string;
  claim_id?: number;
  claim_local_id?: string;
  claim_summary?: string;
  target_family_id?: number;
  target_family_title?: string;
  target_version_id?: number;
  target_paragraph_ids?: number[];
  target_paragraph_labels?: string[];
  suggested_stance?: SuggestedResponseStance;
}

export interface SuggestMatchesResponse {
  version_id: number;
  version_number: number;
  extraction_method: string;
  suggestions: MatchSuggestion[];
}

export interface RegisterClassBucket {
  id: number;
  slug: string;
  label: string;
  count: number;
}

export interface RegisterEvidenceRef {
  label?: string;
  title?: string;
  version?: number;
  kind?: string;
  original_name?: string;
  aliases?: string[];
  binder_leaves?: number;
  flags?: { code: string; label: string }[];
  restricted?: boolean;
}

export interface RegisterVersion {
  id: number;
  version_number: number;
  role: string;
  role_label: string;
  predecessor_id: number | null;
  meaningful_date: string | null;
  date_kind: string;
  date_kind_label: string;
  status: string;
  status_label: string;
  is_current: boolean;
  history_unknown: boolean;
  summary: string;
  /** The title printed on this version ("" when not recorded). */
  title?: string;
  /** Filed, served, entered or pronounced (information only: it can still be deleted). */
  on_record?: boolean;
  evidence: RegisterEvidenceRef | null;
  source_correspondence: { label: string; title: string } | null;
  paragraph_count: number;
  created_at: string;
}

/** A file kept with a court document (a draft, or another file of a version): an evidence item and its saves. */
export interface RegisterFileRef {
  label: string;
  version: number | null;
  original_name: string;
  kind: string | null;
  /** How many saves (versions) of the file are kept. */
  saves: number;
  updated_at: string | null;
}

export interface RegisterDraft {
  id: number;
  title: string;
  note: string;
  beside_version_id: number | null;
  beside_version_number: number | null;
  file: RegisterFileRef;
  created_at: string;
}

export interface RegisterVersionFile {
  id: number;
  version_id: number;
  kind: string;
  kind_label: string;
  note: string;
  file: RegisterFileRef;
}

export interface ProceduralRecipientRow {
  id: number;
  party_id: number | null;
  recipient_name: string;
  method: string;
  method_label: string;
  served_on: string | null;
  acknowledged: boolean;
  notes: string;
  proof: { label: string; version: number } | null;
}

export interface ProceduralEventRow {
  id: number;
  family_id: number | null;
  family_label: string | null;
  family_class: number | null;
  family_doc_type: string | null;
  family_form_number: string;
  family_version_id: number | null;
  version_number: number | null;
  event_kind: string;
  event_kind_label: string;
  actor_id: number | null;
  actor_label: string;
  event_date: string | null;
  event_time: string | null;
  timezone: string;
  certainty: string;
  certainty_label: string;
  title: string;
  notes: string;
  proof: { label: string; version: number } | null;
  source_correspondence: { label: string; title: string } | null;
  claim: { id: number; local_id: string; title: string } | null;
  evidence?: { label: string; version: number } | null;
  recipients: ProceduralRecipientRow[];
  recorded_at: string;
}

export interface RegisterFilers {
  parties: { id: number; name: string; role: string; role_label: string }[];
  groups: { id: number; name: string; kind: string; role: string }[];
}

export interface RegisterItem {
  id: number;
  display_label: string;
  short_name?: string;
  other_names?: string[];
  official_title: string;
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
  party: { id: number; name: string; role: string; role_label: string } | null;
  party_group?: { id: number; name: string; kind: string } | null;
  filers?: RegisterFilers;
  /** Whether we or another party filed it ("" when not stated). */
  filed_by: "" | "us" | "other";
  branch: string;
  branch_label: string;
  related_family: { id: number; display_label: string } | null;
  is_paper_only: boolean;
  current_version: RegisterVersion | null;
  meaningful_date: string | null;
  date_kind: string;
  date_kind_label: string;
  earlier_version_count: number;
  version_count: number;
  served_recipient_count: number;
  event_count: number;
  has_correspondence: boolean;
  /** Every version, newest first: the thread under the row. */
  history: RegisterVersion[];
  drafts?: RegisterDraft[];
  version_files?: RegisterVersionFile[];
}

export interface RegisterListResponse {
  proceeding: string;
  classes: RegisterClassBucket[];
  shortcuts: {
    all: number;
    pleadings: number;
    applications: number;
    orders: number;
    correspondence: number;
  };
  items: RegisterItem[];
  dated_count: number;
  undated_count: number;
  as_of?: string | null;
  open_review_count?: number;
}

export interface RegisterFamilyDetail {
  id: number;
  proceeding: string;
  display_label: string;
  official_title: string;
  home_class: number;
  home_class_label: string;
  doc_type: {
    id: number;
    code: string;
    name: string;
    form_number: string;
    default_route: string;
    is_pleading: boolean;
    is_application: boolean;
    is_order: boolean;
  };
  party: { id: number; name: string; role: string; role_label: string } | null;
  party_group?: { id: number; name: string; kind: string } | null;
  filers?: RegisterFilers;
  /** Whether we or another party filed it ("" when not stated). */
  filed_by: "" | "us" | "other";
  branch: string;
  branch_label: string;
  related_family: { id: number; display_label: string } | null;
  related_children: { id: number; display_label: string; home_class: number }[];
  is_paper_only: boolean;
  short_name?: string;
  other_names?: string[];
  notes: string;
  drafts?: RegisterDraft[];
  version_files?: RegisterVersionFile[];
  versions: RegisterVersion[];
  events: ProceduralEventRow[];
  created_at: string;
  updated_at: string;
}

export interface CourtTimelineResponse {
  proceeding: string;
  dated_count: number;
  undated_count: number;
  items: ProceduralEventRow[];
}

export interface ParagraphClaimLinkRow {
  id: number;
  claim_id: number;
  local_id: string;
  title: string;
  role: string;
  role_label: string;
  note: string;
}

export interface ParagraphResponseRow {
  id: number;
  responding_party_id: number;
  responding_party: string;
  stance: string;
  stance_label: string;
  basis_kind: string;
  basis_kind_label: string;
  rule_reference: string;
  qualification_text: string;
  summary: string;
  responding_paragraph_id: number | null;
  responding_locator: string | null;
}

export interface RegisterParagraphRow {
  id: number;
  part: string;
  /** Headings group paragraphs but carry no number. */
  kind: "paragraph" | "heading";
  /** 0 main paragraph, 1 sub-paragraph, 2 sub-sub-paragraph. */
  level: number;
  label: string;
  /** Typed by hand: kept when renumbering, and the paragraphs after it count on from it. */
  label_pinned: boolean;
  /** The label as printed in the document, when it could be read. */
  source_label: string;
  order: number;
  text: string;
  corrected_text: string;
  /** PDF page the paragraph starts on. */
  page: number | null;
  /** PDF page it ends on, when it runs over a page break. */
  page_end: number | null;
  /** Page corrected by hand; not recalculated. */
  page_manual: boolean;
  /** False when the paragraph's text could not be found in the PDF text, so the page is unchecked. */
  page_verified: boolean;
  anchor_id: number | null;
  claims: ParagraphClaimLinkRow[];
  responses: ParagraphResponseRow[];
}

export type MainNumbering = "1" | "A" | "a" | "I" | "i";
export type SubNumbering = "(a)" | "(i)" | "(1)" | "(A)" | "(I)";

export interface PartNumberingStyle {
  main: MainNumbering;
  sub: SubNumbering;
  subsub: SubNumbering;
  /** False: main numbering continues from the Part before. */
  restart: boolean;
}

export interface VersionParagraphsResponse {
  family_id: number;
  family_label: string;
  version_id: number;
  version_number: number;
  evidence: { label: string; version: number } | null;
  paragraph_styles: Record<string, PartNumberingStyle>;
  paragraphs: RegisterParagraphRow[];
}

export interface ParagraphLabelChange {
  id: number;
  old: string;
  new: string;
}

/** Reply to a paragraph edit: the updated list and the labels it renumbered. */
export interface ParagraphEditResponse extends VersionParagraphsResponse {
  changes: ParagraphLabelChange[];
}

/** Reply to a dry run: what would be renumbered, and how many of those paragraphs have links or responses. */
export interface ParagraphEditPreview {
  dry_run: true;
  changes: ParagraphLabelChange[];
  linked: number;
}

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
  id: number;
  part: string;
  paragraph_number: string;
  text: string;
  page_label: string;
  claim_links?: Array<{ id: number; claim_id: number; local_id?: string; claim_local_id?: string; title?: string; role: string }>;
  response_count?: number;
}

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
}

export interface ConfirmParagraphMappingInput {
  id?: number;
  old_paragraph_id: number | null;
  new_paragraph_id: number | null;
  kind: ParagraphMappingKind;
  carry_links: boolean;
  summary: string;
}

export interface ConfirmParagraphComparisonPayload {
  from_version_id: number;
  to_version_id: number;
  activate_version?: boolean;
  mappings: ConfirmParagraphMappingInput[];
}

export interface ConfirmParagraphComparisonResponse {
  mappings: ParagraphMappingItem[];
  created_review_items: ReviewQueueItem[];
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
