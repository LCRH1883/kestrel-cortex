/**
 * Shared contracts for frozen, audience-cleared exports ("Prepare presentation"). Endpoints under
 * /api/proceedings/<code>/analysis/exports. The snapshot `data` is ALSO the JSON file inside the export: anything in
 * it reaches the audience, so it carries only cleared material and never says what was left out.
 */

export type ExportKind = "chronology" | "matrix" | "relationship" | "proof" | "key_events" | "worksheet";
export type Audience = "private" | "shareable";
export type ExportFormat = "pdf" | "html" | "svg" | "json" | "zip";

export interface ExportRequest {
  kind: ExportKind;
  audience: Audience; // key_events and worksheet are private only (400 for shareable)
  title?: string;
  scope: { kind: "case" | "claim" | "incident" | "argument" | "view"; id?: string | number };
  // case: whole chronology; claim: local id; incident: local id; argument: id; view: saved GraphView id
  compare?: string[]; // relationship only; mode is always strict for exports (only what this case may see)
  date_from?: string;
  date_to?: string;
  binder_edition_id?: number | null; // must be a FROZEN edition of this proceeding
  formats?: ExportFormat[]; // default all applicable
}

export interface ExportSummary {
  id: number;
  local_id: string; // EX1
  title: string;
  kind: ExportKind;
  kind_label: string;
  audience: Audience;
  audience_label: string;
  status: "queued" | "building" | "ready" | "failed";
  status_label: string;
  error: string;
  binder_edition: { id: number; label: string } | null; // "Trial binder, edition 1"
  created_at: string;
  frozen_at: string | null;
  manifest_sha256: string;
  files: { name: string; media_type: string; size: number; sha256: string; href: string }[];
  omitted_count: number; // shown in the app only ("3 records not cleared for this audience were left out")
}

export interface ExportDetail extends ExportSummary {
  request: ExportRequest;
  data: SnapshotData | null;
}

// ---------------------------------------------------------------- frozen snapshot data (format v1)

export interface SourceRef {
  ref: string; // "S1": numbered in first-use order
  evidence_label: string; // global evidence id, e.g. EV-0042
  case_labels: string[]; // this proceeding's own exhibit/alias labels
  title: string;
  version: number;
  page_start: number | null;
  page_end: number | null;
  quote: string; // ≤ 600 chars; "" for region anchors (description used instead)
  paper: { edition: string; volume: string; tab: string; leaf: string }[]; // in the chosen edition only
  paper_missing: boolean; // true = "No binder placement in this edition"
}

export interface AuthorityRef {
  ref: string; // "L1"
  citation: string;
  pinpoint: string; // "paras. 14–16"
  role: string; // supporting / adverse / limiting / distinguishing
}

export interface SnapshotData {
  format: "case-organizer.analysis-snapshot/1";
  kind: ExportKind;
  title: string;
  audience: Audience;
  proceeding: { code: string; title: string };
  frozen_at: string;
  binder_edition: { label: string; frozen_at: string; manifest_sha256: string } | null;
  scope: string; // plain description, e.g. "Allegation A12: Contractor told to stop work"
  filters: string[]; // plain descriptions of what was applied
  revisions: { inputs_sha256: string; records: { kind: string; id: number; revision: number | null }[] };
  legend: { key: string; label: string; description: string }[];
  notice: string; // e.g. "Prepared from the private working analysis. Not evidence and not a finding."
  chronology?: {
    rows: {
      n: number;
      date_label: string;
      precision: string;
      description: string;
      dispute: string; // "Disputed" / "Accounts differ" / ""
      sources: string[];
    }[];
  };
  matrix?: {
    claims: {
      local_id: string;
      title: string;
      elements: {
        label: string;
        propositions: {
          local_id: string;
          text: string;
          supporting: string[];
          contrary: string[];
          qualifying: string[];
          positions: { party: string; stance: string }[];
        }[];
        authorities: string[];
        gaps: string[]; // private audience only
      }[];
    }[];
  };
  relationship?: {
    diagrams: {
      n: number;
      title: string;
      nodes: { id: string; label: string; kind: string }[]; // ids N1… (never database or exhibit ids)
      edges: { id: string; from: string; to: string; label: string; register: string }[];
    }[];
    register: { ref: string; relation: string; from: string; to: string; explanation: string; sources: string[] }[];
  };
  proof?: {
    steps: {
      local_id: string;
      conclusion: string;
      reasoning: string;
      groups: { label: string; kind_label: string; premises: { label: string; sources: string[] }[] }[];
      challenges: { kind_label: string; by: string; reasoning: string; sources: string[] }[];
      authorities: string[];
      prompts: string[]; // review prompts (private audience only)
    }[];
    key: { term: string; meaning: string }[];
  };
  key_events?: { rows: { date_label: string; description: string; priority: string; explanation: string; indicators: string }[] };
  worksheet?: {
    arguments: { title: string; side: string; steps: string[]; gaps: string[] }[];
  };
  sources: SourceRef[];
  authorities: AuthorityRef[];
}
