// Types mirroring server/review/api.py
import { STATUS_WORDS } from "./inboxQueues";

export type IntakeStatus = "unreviewed" | "in_review" | "classified" | "deferred" | "out_of_scope";
export type JobStatus = "queued" | "running" | "succeeded" | "partial" | "failed" | "blocked";

type Tone = "ok" | "warn" | "err" | "neutral";

/** Review statuses with the Inbox's words for them (see inboxQueues.ts). */
export const INTAKE_STATUS: { value: IntakeStatus; label: string; tone: Tone }[] = [
  { value: "unreviewed", label: STATUS_WORDS.unreviewed, tone: "warn" },
  { value: "in_review", label: STATUS_WORDS.in_review, tone: "neutral" },
  { value: "classified", label: STATUS_WORDS.classified, tone: "ok" },
  { value: "deferred", label: STATUS_WORDS.deferred, tone: "neutral" },
  { value: "out_of_scope", label: STATUS_WORDS.out_of_scope, tone: "neutral" },
];

/** The status chip's tone for each review status. */
export const STATUS_CHIP: Record<IntakeStatus, "info" | "ok" | "neutral"> = {
  unreviewed: "info", in_review: "info", classified: "ok", deferred: "neutral", out_of_scope: "neutral",
};

/** What reading a file's text came to, in words; nothing to say when it worked. */
export const READING_WORDS: Record<JobStatus, string> = {
  queued: "Waiting to be read",
  running: "Being read now",
  succeeded: "",
  partial: "Only part of the text could be read",
  failed: "Could not be read",
  blocked: "Not read",
};

export const JOB_STATUS: { value: JobStatus; label: string; tone: Tone }[] = [
  { value: "queued", label: "Queued", tone: "neutral" },
  { value: "running", label: "Running", tone: "neutral" },
  { value: "succeeded", label: "Succeeded", tone: "ok" },
  { value: "partial", label: "Partial", tone: "warn" },
  { value: "failed", label: "Failed", tone: "err" },
  { value: "blocked", label: "Blocked", tone: "neutral" },
];

export const METHODS: { value: string; label: string }[] = [
  { value: "disclosure", label: "List of documents / disclosure" },
  { value: "own_records", label: "Own records" },
  { value: "filed", label: "Filed in court" },
  { value: "third_party", label: "From a third party" },
  { value: "public", label: "Public source" },
  { value: "other", label: "Other" },
];

export const PURPOSES = [
  { value: "litigation", label: "Preparing this proceeding" },
  { value: "hearing", label: "Use at a hearing" },
];

export const AUDIENCES = [
  { value: "private", label: "Private work product" },
  { value: "shareable", label: "May be shared with the court/parties" },
];

export const RELEVANCE = [
  { value: "unreviewed", label: "Not reviewed" },
  { value: "relevant", label: "Relevant" },
  { value: "potentially_relevant", label: "Potentially relevant" },
  { value: "not_relevant", label: "Not relevant" },
];

export const PRIVILEGE_STATES = [
  { value: "not_assessed", label: "Not assessed" },
  { value: "potential", label: "Possible privilege — needs review" },
  { value: "asserted", label: "Privilege claimed" },
  { value: "reviewed_no_privilege", label: "Reviewed — no privilege claimed" },
  { value: "disputed", label: "Privilege disputed" },
  { value: "released", label: "Released / waiver recorded" },
];

export const GROUNDS = [
  { value: "solicitor_client", label: "Solicitor-client" },
  { value: "litigation", label: "Litigation" },
  { value: "settlement", label: "Settlement" },
  { value: "other", label: "Other" },
];

export const RESTRICTION_CATEGORIES = [
  { value: "private", label: "Private" },
  { value: "personal_sensitive", label: "Personal / sensitive" },
  { value: "discovery_use_restricted", label: "Discovery-use restricted" },
  { value: "sealed", label: "Sealed / court-order restricted" },
  { value: "other", label: "Other restriction" },
];

export interface Flag {
  code: string;
  label: string;
}

export interface JobBrief {
  id: number;
  status: JobStatus;
  status_label: string;
  failed_step: string;
  error: string;
  attempts: number;
  can_retry: boolean;
}

export interface InboxRow {
  area?: string;
  id: number;
  label: string;
  title: string;
  is_synthetic: boolean;
  original_filename: string;
  method: string;
  method_label: string;
  received_from: string;
  received_on: string | null;
  origin_proceeding: string | null;
  conditions: string;
  created_at: string;
  sent_at?: string | null;
  sender_name?: string | null;
  sender_address?: string | null;
  /** "outgoing" when you sent it (e.g. it came from a folder marked as sent mail). */
  direction?: "incoming" | "outgoing" | "internal" | "";
  has_attachments?: boolean;
  kind: string | null;
  version: number | null;
  size: number;
  status: IntakeStatus;
  status_label: string;
  notes: string;
  batch: { id: number; label: string; created_at: string } | null;
  proceedings: { code: string; purpose: string; audience: string; status: string }[];
  duplicates: { acquisition_id: number; label: string }[];
  processing: JobBrief | null;
  flags: Flag[];
  needs_privilege_review: boolean;
}

export interface BatchSummary {
  id: number;
  label: string;
  source_type: string;
  status: string;
  counts: Record<string, number>;
  created_at: string;
}

export interface InboxResponse {
  results: InboxRow[];
  total: number;
  batches: BatchSummary[];
  status_counts: Record<IntakeStatus, number>;
  /** Correspondence inbox only: in no case yet, in a case, everything (attachments are counted with their email). */
  sort_counts?: { unsorted: number; sorted: number; all: number };
}

export interface AssignPreviewItem {
  acquisition_id: number;
  label: string;
  title: string;
  original_filename: string;
  intake_status: IntakeStatus;
  action: string;
  warnings: string[];
}

export interface AssignResponse {
  dry_run: boolean;
  proceeding?: string;
  items: AssignPreviewItem[];
  count: number;
  cases?: { proceeding: string; items: AssignPreviewItem[]; count: number }[];
}

export interface ProcessingJob {
  id: number;
  label: string;
  title: string;
  version: number;
  original_name: string;
  kind: string;
  generation: number;
  profile: string;
  status: JobStatus;
  status_label: string;
  raw_status: string;
  failed_step: string;
  error: string;
  attempts: number;
  page_count: number | null;
  queued_at: string;
  started_at: string | null;
  finished_at: string | null;
  can_retry: boolean;
}

export interface DecisionRow {
  id: number;
  version: number | null;
  proceeding: string | null;
  purpose: string;
  relevance: string;
  relevance_label: string;
  rationale: string;
  reviewer: string | null;
  reviewed_at: string;
  supersedes: number | null;
  current: boolean;
}

export interface AssessmentRow {
  id: number;
  version: number | null;
  acquisition: number | null;
  proceeding: string | null;
  state: string;
  state_label: string;
  grounds: string[];
  grounds_labels: string[];
  other_ground: string;
  private_rationale: string;
  approved_public_description: string;
  reviewer: string | null;
  reviewed_at: string;
  supersedes: number | null;
  current: boolean;
}

export interface RestrictionRow {
  id: number;
  label: string;
  acquisition: number | null;
  category: string;
  category_label: string;
  proceedings: string[];
  audience: "all" | "shared";
  basis: string;
  other_text: string;
  effective_from: string | null;
  effective_to: string | null;
  active: boolean;
  created_at: string;
  created_by: string | null;
  lifted_at: string | null;
  lifted_by: string | null;
  lift_reason: string;
}

export interface FamilyMember {
  label: string;
  title: string;
  role: string;
  filename: string;
  child_acquisition_id: number | null;
}

export interface ItemReview {
  item: { label: string; title: string; is_synthetic: boolean };
  proceeding: string | null;
  flags: Flag[];
  destinations: Record<string, { allowed: boolean; reason_code: string }>;
  versions: { number: number; original_name: string; kind: string }[];
  acquisitions: {
    id: number;
    original_filename: string;
    method_label: string;
    received_from: string;
    intake_status: IntakeStatus;
    grants: { proceeding: string; purpose: string; audience: string; status: string }[];
  }[];
  relevance: DecisionRow[];
  privilege: AssessmentRow[];
  restrictions: RestrictionRow[];
  tags: { id: number; tag_id: number; name: string; color: string; proceeding: string | null }[];
  family: {
    parents: FamilyMember[];
    children: FamilyMember[];
    parents_hidden?: number;
    children_hidden?: number;
  };
}

export interface TagRow {
  id: number;
  name: string;
  color: string;
  description: string;
}
