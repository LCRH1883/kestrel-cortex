import { apiUrl } from "./http.ts";
export * from "./http.ts";

// ---- Types mirroring server/cases/api.py ----

export type Side = "ours" | "opposing" | "neutral";
export type Stance = "alleges" | "admits" | "denies" | "partly" | "no_knowledge" | "not_answered";

export interface ProceedingParty {
  id: number;
  name: string;
  short_name: string;
  role: string;
  role_label: string;
  side: Side;
  party_id: number;
  kind: "person" | "organization";
  order: number;
  status: "proposed" | "named" | "added" | "removed";
}

export interface Proceeding {
  id: number;
  code: string;
  /** The user's name for the case; the only field needed to start one. */
  label: string;
  /** Empty until the case has one. */
  court_file_number: string;
  court: string;
  registry: string;
  title: string;
  /** False when the title is built from the parties. */
  title_is_custom: boolean;
  notes: string;
  status: string;
  is_synthetic: boolean;
  parties: ProceedingParty[];
  claim_count: number;
  /** Stage on the All cases board; null = no stage. */
  stage?: number | null;
  stage_name?: string;
}

export interface ClaimRow {
  id: number;
  local_id: string;
  title: string;
  status: "open" | "agreed" | "withdrawn" | "struck" | "decided";
  /** The lead party bringing the claim; empty when the claim is brought by a group or nobody yet. */
  advanced_by: ProceedingParty | null;
  positions: { party_id: number; party: string; stance: Stance }[];
  pleaded_at: string | null;
  evidence: { supports: number; contradicts: number; context: number };
  /** Place in the case's claim order (sets report order). */
  order?: number;
  /** Chronology events linked to the claim. */
  event_count?: number;
}

export interface ParagraphRef {
  id: number;
  label: string;
  part: string;
  text: string;
  version_id: number;
  version_title: string;
  doc_type: string;
  filed_on: string | null;
  version_status: string;
  is_current: boolean;
}

export interface PositionDetail {
  id: number;
  party: ProceedingParty;
  stance: Stance;
  stance_label: string;
  summary: string;
  paragraph: ParagraphRef | null;
}

export interface ClaimBrief {
  id: number;
  proceeding: string;
  local_id: string;
  title: string;
  status: ClaimRow["status"];
  advanced_by: ProceedingParty | null;
  sides: ClaimSides;
  pleaded: ParagraphRef[];
  positions: PositionDetail[];
  evidence_uses: import("@caseorg/viewers/pdf/types").EvidenceUse[];
  arguments: unknown[];
  authorities: unknown[];
  events: unknown[];
  gaps: string[];
}

export type Joinder = "not_stated" | "joint" | "several" | "joint_several" | "alternative";

/** A party one side of a claim covers: chosen on its own (via_group null) or through a group. */
export interface CoveredParty {
  id: number;
  name: string;
  short_name: string;
  role: string;
  role_label: string;
  via_group: { id: number; name: string } | null;
  /** Joined the group after the claim chose the group. */
  added_after_selection: boolean;
}

export interface ClaimSide {
  party_ids: number[];
  group_ids: number[];
  joinder: Joinder;
  covered: CoveredParty[];
}

export interface ClaimSides {
  advanced_by: ClaimSide;
  against: ClaimSide;
}

export interface HealthCheck {
  ok: boolean;
  /** "not_checked": the app could not or does not look, so it is neither fine nor a problem. */
  status?: string;
  detail: string;
  /** External programs: a missing optional tool only switches its feature off (OCR, Word → PDF). */
  optional?: boolean;
  path?: string | null;
  version?: string | null;
}

export interface CoverageSource {
  label: string;
  title: string;
  version: number;
  kind: string;
  original_name: string;
  extraction: RunSummary;
}

/** Newest extraction run per document version, counted by status. */
export type CoverageCounts = Record<RunStatus, number> & { no_run?: number };

export interface Health {
  ok: boolean;
  checks: Record<string, HealthCheck>;
  coverage?: {
    totals: CoverageCounts;
    /** Present when the request named ?proceeding=CODE; scoped through documents.scope. */
    proceeding: { proceeding: string; counts: CoverageCounts; sources: CoverageSource[] } | null;
  };
}

export interface Session {
  authenticated: boolean;
  username?: string;
  needs_setup?: boolean;
  /** When this sign-in ends by itself; null when it does not (desktop app). */
  limits?: { idle_seconds: number | null; ends_in: number } | null;
}

// ---- Evidence (server/documents/api.py) ----

export type RunStatus = "pending" | "running" | "ready" | "needs_review" | "failed" | "unsupported";

export interface RunSummary {
  id: number;
  generation: number;
  status: RunStatus;
  status_label: string;
  page_count: number | null;
  ocr_pages: number[];
  failed_step: string;
  error: string;
  attempts: number;
  has_reading_copy: boolean;
  reading_copy_kind?: string | null;
  can_retry: boolean;
  /** The run was a user-requested OCR of every page. */
  forced_ocr?: boolean;
  finished_at: string | null;
}

export interface VersionSummary {
  number: number;
  kind: string;
  /** Reading format for verified files stored under a shared kind, e.g. ODS. */
  reader_kind?: string;
  original_name: string;
  size: number;
  sha256: string;
  created_at: string;
  /** Set when the original is on an evidence drive, with the drive's last known state. */
  storage?: { drive: string; status: "online" | "offline" | "read_only"; status_label: string } | null;
  extraction: RunSummary | null;
  /** On a replacement file: what happened to the earlier version's passages (null when nothing was carried). */
  passages?: PassageCarry | null;
}

/** Passages found in a replacement file moved onto it; the rest stay on their earlier version, flagged. */
export interface PassageCarry {
  moved: number;
  left: { anchor_id: number; version: number; page: number | null; status: "not_found" | "region" | "several" | "found"; quote: string; words?: string }[];
}

export type EvidenceRelationship =
  | "related" | "supports" | "supported_by" | "contradicts" | "attachment" | "has_attachment" | "duplicate";

export interface EvidenceOrigin {
  case_code: string;
  case_label: string;
  item_label: string;
  version: number | null;
  sha256: string;
  case_exists: boolean;
}

export interface EvidenceRow {
  label: string;
  /** Other evidence visible in this case, linked in either direction. */
  related_labels?: string[];
  /** Relationship from this item's perspective, keyed by the other visible label. */
  related_types?: Record<string, EvidenceRelationship>;
  title: string;
  kind: string | null;
  /** Non-null only for email items: true when explicitly brought into or tagged as Evidence. */
  in_evidence?: boolean | null;
  /** The area of the case the item was moved to (e.g. "court_documents"); "" when it is working evidence. */
  placed_in?: string;
  /** "" = evidence; "court_documents" / "correspondence" = another kind of file with its own numbers (CD-, COR-). */
  area?: string;
  /** An evidence copy (Mark as evidence): the label of the court document, letter or email it was copied from. */
  copied_from?: string | null;
  version: VersionSummary | null;
  version_count: number;
  received_from: string;
  received_on: string | null;
  created_at: string;
  /** Review badges for this proceeding (privilege, restriction, family hold). */
  flags?: ReviewFlag[];
  /** Document date, type, author and folder (CF3); emails and chats read theirs from the message. */
  details?: EvidenceDetailsSummary;
  /** Events in this case's chronology that cite the item. */
  events?: number;
  /** Court exhibit number, when a hearing gave the item one (added by the legal module). */
  exhibit?: string;
  /** A physical item held with no file. */
  placeholder?: boolean;
  /** The date the user gave the item itself (Details shows the effective date in `details`). */
  document_date?: string | null;
  /** The upload (import batch) the item's first copy came in with, for the Files view tabs. */
  upload?: EvidenceUpload | null;
  /** Non-blocking provenance when this item was copied from another case. */
  origin?: EvidenceOrigin | null;
}

export interface EvidenceUpload {
  id: number;
  created_at: string;
  source_type: string;
}

/** Evidence › Files tab counts for one privilege side (server: review/list_views.py). */
export interface EvidenceViewCounts {
  view: "court" | "privileged" | "all";
  total: number;
  unreviewed: number;
  part_read: number;
  undated: number;
  /** Newest first. */
  uploads: (EvidenceUpload & { count: number })[];
}

export interface EvidenceDetailsSummary {
  document_date: string | null;
  date_precision: "day" | "month" | "year";
  document_type: string;
  author: string;
  document_number: string;
  source_folder: string;
}

export interface ReviewFlag {
  code: string;
  label: string;
}

export interface EvidenceDetail {
  label: string;
  /** Other evidence visible in this case, linked in either direction. */
  related_labels?: string[];
  /** Relationship from this item's perspective, keyed by the other visible label. */
  related_types?: Record<string, EvidenceRelationship>;
  title: string;
  /** "" = evidence; "court_documents" / "correspondence" = not evidence (own numbers). */
  area?: string;
  /** An evidence copy of a court document or letter: where it came from. */
  attachment_origins?: { parent: string; version: number; child_version: number; occurrence: number | null; locator?: string }[];
  copied_from?: { label: string; version: number | null } | null;
  /** Evidence copies made from this court document or letter. */
  evidence_copies?: string[];
  /** Other items in this case holding the same bytes, recorded separately (as the import reports it). */
  duplicate_of?: string[];
  /** Numbers the item had before (EV- before it became CD-). */
  /** A physical item held with no file: nothing to open or download. */
  placeholder?: boolean;
  old_labels?: string[];
  /** Non-blocking provenance when this item was copied from another case. */
  origin?: EvidenceOrigin | null;
  flags?: ReviewFlag[];
  versions: VersionSummary[];
  filing_record?: {
    placement: string | null;
    reviews?: { id: number; at: string; actor_label: string; relevance: string }[];
    events: { id: number; action: "evidence.moved" | "evidence.placed"; at: string; actor_label: string }[];
  };
  acquisitions: {
    id: number;
    recorded_by?: string | null;
    original_filename: string;
    method: string;
    received_from: string;
    received_on: string | null;
    conditions: string;
    created_at: string;
    grants: {
      id: number;
      purpose: string;
      audience: string;
      status: string;
      basis: string;
      latest_change: GrantChange | null;
      history?: Omit<GrantChange, "reason">[];
    }[];
  }[];
}

/** One logged change of a use grant's status (revoked, approved again), with its reason. */
export interface GrantChange {
  id: number;
  from_status: string;
  to_status: string;
  reason: string;
  changed_at: string;
  changed_by: string | null;
}

/** A record that already used the item in this case and stays as it is (frozen edition, filed document, ...). */
export interface KeptUse {
  kind: string;
  label: string;
  detail: string;
}

export interface GrantRevokeResult {
  label: string;
  /** Another approved copy or purpose still keeps the item in this case. */
  still_in_case: boolean;
  kept: KeptUse[];
}

export interface MaildirReport {
  imported: { path: string; label: string }[];
  skipped: { path: string; reason: string }[];
  failed: { path: string; reason: string }[];
}

export interface ImportResponse {
  maildir?: MaildirReport;
  /** "" when a ZIP archive imported no new file. */
  label: string;
  /** A ZIP archive: what each file in it became. */
  archive?: {
    imported: { path: string; label: string; title: string; folder: string; area: string; replayed: boolean }[];
    duplicates: { path: string; labels: string[] }[];
    skipped: { path: string; reason: string }[];
    folders: string[];
  };
  title: string;
  version: VersionSummary;
  acquisition_id: number;
  /** Where the file was filed: "" evidence, "correspondence" (emails always are), "court_documents". */
  area?: string;
  /** Null when the file went to the Evidence Inbox. */
  proceeding?: string | null;
  inbox?: boolean;
  replayed: boolean;
  duplicate_of: string[];
  duplicate_elsewhere: boolean;
}

export function fileUrl(code: string, label: string, version: number, copy: "original" | "reading" = "original") {
  return apiUrl(`proceedings/${code}/evidence/${encodeURIComponent(label)}/versions/${version}/file?copy=${copy}`);
}

export function csrfHeader(): string {
  const match = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
  return match ? decodeURIComponent(match[1]) : "";
}
