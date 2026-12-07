// Same-origin JSON client. Django session cookie + CSRF header.

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
    /** The parsed JSON error body, when there was one (e.g. a 409 with `existing_id`). */
    public data?: Record<string, unknown>,
  ) {
    super(message);
  }
}

function csrfToken(): string {
  const match = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
  return match ? decodeURIComponent(match[1]) : "";
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const method = (init.method ?? "GET").toUpperCase();
  const headers = new Headers(init.headers);
  headers.set("Accept", "application/json");
  if (method !== "GET" && method !== "HEAD") {
    headers.set("X-CSRFToken", csrfToken());
    if (init.body && !(init.body instanceof FormData)) headers.set("Content-Type", "application/json");
  }
  const res = await fetch(`/api/${path}`, { ...init, headers, credentials: "same-origin" });
  if (!res.ok) {
    let detail = res.statusText;
    let data: Record<string, unknown> | undefined;
    try {
      data = await res.json();
      detail = (data?.detail as string) ?? detail;
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(res.status, detail, data);
  }
  // 204 No Content (e.g. a DELETE) has no body to read.
  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}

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
}

export interface Proceeding {
  id: number;
  code: string;
  court_file_number: string;
  court: string;
  registry: string;
  title: string;
  status: string;
  is_synthetic: boolean;
  parties: ProceedingParty[];
  claim_count: number;
}

export interface ClaimRow {
  id: number;
  local_id: string;
  title: string;
  status: "open" | "agreed" | "withdrawn" | "decided";
  advanced_by: ProceedingParty;
  positions: { party_id: number; party: string; stance: Stance }[];
  pleaded_at: string | null;
  evidence: { supports: number; contradicts: number; context: number };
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
  advanced_by: ProceedingParty;
  pleaded: ParagraphRef[];
  positions: PositionDetail[];
  evidence_uses: import("@caseorg/viewers/pdf/types").EvidenceUse[];
  arguments: unknown[];
  authorities: unknown[];
  events: unknown[];
  gaps: string[];
}

export interface HealthCheck {
  ok: boolean;
  detail: string;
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
  can_retry: boolean;
  /** The run was a user-requested OCR of every page. */
  forced_ocr?: boolean;
  finished_at: string | null;
}

export interface VersionSummary {
  number: number;
  kind: string;
  original_name: string;
  size: number;
  sha256: string;
  created_at: string;
  extraction: RunSummary | null;
}

export interface EvidenceRow {
  label: string;
  title: string;
  kind: string | null;
  version: VersionSummary | null;
  version_count: number;
  received_from: string;
  received_on: string | null;
  created_at: string;
  /** Review badges for this proceeding (privilege, restriction, family hold). */
  flags?: ReviewFlag[];
}

export interface ReviewFlag {
  code: string;
  label: string;
}

export interface EvidenceDetail {
  label: string;
  title: string;
  flags?: ReviewFlag[];
  versions: VersionSummary[];
  acquisitions: {
    id: number;
    original_filename: string;
    method: string;
    received_from: string;
    received_on: string | null;
    conditions: string;
    created_at: string;
    grants: { purpose: string; audience: string; status: string; basis: string }[];
  }[];
}

export interface ImportResponse {
  label: string;
  title: string;
  version: VersionSummary;
  acquisition_id: number;
  /** Null when the file went to the Evidence Inbox. */
  proceeding?: string | null;
  inbox?: boolean;
  replayed: boolean;
  duplicate_of: string[];
  duplicate_elsewhere: boolean;
}

export function fileUrl(code: string, label: string, version: number, copy: "original" | "reading" = "original") {
  return `/api/proceedings/${code}/evidence/${encodeURIComponent(label)}/versions/${version}/file?copy=${copy}`;
}

export function csrfHeader(): string {
  const match = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
  return match ? decodeURIComponent(match[1]) : "";
}
