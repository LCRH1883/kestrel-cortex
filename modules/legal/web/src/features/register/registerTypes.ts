// The court document register: document types, documents, versions, files and events.
import type { PleadingAnswers } from "./paragraphTypes";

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
  replaced_by?: { id: number; label: string } | null;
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

/** Why a document is no longer in force although it has no newer version. */
export interface DocumentEnding {
  kind: string;
  label: string;
  /** "was struck out on 2025-03-04" */
  text: string;
  date: string | null;
  replaced_by: { id: number; label: string } | null;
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
  ended?: DocumentEnding | null;
  has_correspondence: boolean;
  /** Every version, newest first: the thread under the row. */
  history: RegisterVersion[];
  drafts?: RegisterDraft[];
  version_files?: RegisterVersionFile[];
  /** How much of a pleading each party has answered; null for other documents and when no answer is recorded. */
  answers: PleadingAnswers | null;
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
  ended?: DocumentEnding | null;
  created_at: string;
  updated_at: string;
}

export interface CourtTimelineResponse {
  proceeding: string;
  dated_count: number;
  undated_count: number;
  items: ProceduralEventRow[];
}
