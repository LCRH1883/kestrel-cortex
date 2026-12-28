/** Types mirroring modules/legal/caseorg_legal/production/api.py. */

export type Format = "native" | "pdf";

export interface EntryRow {
  id: number;
  order: number;
  label: string;
  title: string;
  available: boolean;
  version: number;
  format: Format;
  format_label: string;
  /** Set when the edition is frozen (e.g. "P-0001"); null in a draft until then. */
  production_number: string | null;
  bates_pages?: { page: number; identifier: string }[];
  page_count: number | null;
}

export interface Withdrawn {
  production_number: string;
  evidence_label: string;
  version: number;
  since_edition: number;
}

export interface EditionSummary {
  id: number;
  production_id: number;
  number: number;
  status: "draft" | "frozen";
  status_label: string;
  frozen: boolean;
  frozen_at: string | null;
  frozen_by: string | null;
  format_default: Format;
  manifest_sha256: string;
  entry_count: number;
  created_at: string;
  /** The first date the user recorded sending it (YYYY-MM-DD); null means "Not recorded as sent". */
  sent_on: string | null;
}

export type DeliveryMethod = "email" | "mail" | "courier" | "hand" | "file_share" | "other";

/** "I sent this edition on <date> by <method> to <recipient>." Append-only. */
export interface Delivery {
  id: number;
  delivered_on: string;
  method: DeliveryMethod;
  method_label: string;
  recipient: string;
  note: string;
  recorded_by: string;
  recorded_at: string;
}

export interface EditionDetail extends EditionSummary {
  entries: EntryRow[];
  withdrawn: Withdrawn[];
  deliveries: Delivery[];
}

export interface ProductionRow {
  id: number;
  title: string;
  recipient: string;
  created_at: string;
  editions: EditionSummary[];
}

export type ProblemAction = "make_pdf" | "use_original";

export interface Problem {
  code: string;
  entry_id: number | null;
  label: string | null;
  message: string;
  actions?: ProblemAction[];
}

export interface Preflight {
  edition: number;
  frozen: boolean;
  blockers: Problem[];
  warnings: Problem[];
  can_freeze: boolean;
}

export interface LeakFinding {
  file: string;
  kind: string;
  message: string;
}

export interface VersionStatus {
  version: number;
  statuses: { code: string; text: string; edition?: number; production?: number; production_number?: string; sent_on?: string | null }[];
  redaction_confirmed?: boolean;
  generated_redaction?: boolean;
  redaction_source_pdf?: boolean;
  redaction_shareable?: boolean;
}

export interface ItemProductionStatus {
  label: string;
  versions: VersionStatus[];
  needs_redaction?: boolean;
}

// ---- Draft privilege list (Form 22 Part 4), production/schedule_api.py ----

export type RowState = "ready" | "description_needed" | "claim_changed";

export interface ScheduleSummary {
  id: number;
  number: number;
  status: "draft" | "approved";
  status_label: string;
  approved: boolean;
  approved_at: string | null;
  approved_by: string | null;
  snapshot_sha256: string;
  row_count: number;
  created_at: string;
}

export interface ScheduleRow {
  id: number;
  doc_number: number;
  doc_date: string | null;
  /** False when the document has a date in its evidence details (change it there). */
  date_editable: boolean;
  description: string;
  grounds: string;
  listed_on: string | null;
  state: RowState;
  /** For your own screen only; never printed on the list. */
  label: string;
  version: number | null;
  assessment: {
    state_label: string;
    grounds: string;
    applies_to: string;
    description: string;
    reviewed_at: string;
    reviewer: string;
  };
}

export interface ScheduleProblem {
  code: RowState;
  row_id: number;
  message: string;
}

export interface ScheduleDetail extends ScheduleSummary {
  rows: ScheduleRow[];
  problems: ScheduleProblem[];
}
