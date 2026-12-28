// Types and calls mirroring server/authorities (api.py, services.py).

import { api, ApiError } from "@caseorg/api-client/api";
import type { TreatmentSummary } from "./research/treatmentTypes";

export type PinpointRole = "supporting" | "adverse" | "limiting" | "distinguishing";

export interface AuthoritySummary {
  id: number;
  style_of_cause: string;
  neutral_citation: string;
  reporter_citation: string;
  citation: string;
  court: string;
  year: number | null;
  jurisdiction: string;
  url: string;
  /** The imported copy, only when it is permitted in this proceeding. */
  copy: { label: string; title: string } | null;
  copy_hidden: boolean;
  /** General notes, shared across all cases. Case-specific notes are `case_notes` on the detail. */
  notes: string;
  source: AuthoritySource;
  canlii_db: string;
  canlii_case_id: string;
  /** ISO date. */
  decision_date: string | null;
  docket_number: string;
  language: string;
  /** The CanLII page: the pasted address, or one built from the CanLII ids (see `canlii_url_derived`); "" when unknown. */
  canlii_url: string;
  /** True when `canlii_url` was built from the citation rather than pasted. */
  canlii_url_derived: boolean;
  /** CanLII search for the neutral citation, else the style of cause. */
  canlii_search_url: string;
  /** Later cases citing this authority (step 5 treatment check); absent on older servers. */
  treatment?: TreatmentSummary;
}

export type AuthoritySource = "manual" | "canlii" | "a2aj";

/** A note on an authority that belongs to one proceeding only. */
export interface AuthorityNoteOut {
  id: number;
  body: string;
  /** Username. */
  author: string;
  created_at: string;
  updated_at: string;
}

export interface Pinpoint {
  id: number;
  authority_id: number;
  kind: "para" | "page";
  start: string;
  end: string;
  label: string;
  proposition: string;
  quote: string;
  source: { anchor_id: number; label: string; version: number; page_start: number | null; page_end: number | null; quote: string } | null;
  source_hidden: boolean;
  verified_on: string | null;
  treatment_checked_on: string | null;
  /** Whether it still points to the newest copy; "" when its passage is not available here. */
  copy_state?: "current" | "older_copy" | "number_differs" | "by_hand" | "";
  /** With "older_copy": the newest version here, and whether there is something for a person to decide. */
  copy_version?: number;
  copy_ask?: boolean;
}

export interface AuthorityUse {
  id: number;
  role: PinpointRole;
  role_label: string;
  note: string;
  claim: string | null;
  claim_title: string | null;
  argument: { id: number; title: string; side: string } | null;
  /** Set when the pinpoint governs one legal element of the claim (analysis workspace). */
  element?: { id: number; label: string } | null;
  pinpoint: Pinpoint;
  authority: AuthoritySummary;
}

export interface AuthorityRow extends AuthoritySummary {
  pinpoint_count: number;
  use_count: number;
  /** Notes for this proceeding only. */
  case_note_count: number;
}

export interface AuthorityDetail extends AuthoritySummary {
  pinpoints: (Pinpoint & { uses: AuthorityUse[] })[];
  use_count: number;
  /** The copy is a text the app got from A2AJ, so a newer one can be looked for. */
  copy_fetched?: boolean;
  /** This proceeding's notes only. */
  case_notes: AuthorityNoteOut[];
}

export type ReferenceKind = "canlii_url" | "neutral_citation" | "canlii_citation" | "canlii_short_link" | "unknown";

/** Suggested form values read (offline) from a pasted CanLII link or citation; "" / null when unknown. */
export interface ParsedReferenceFields {
  style_of_cause: string;
  neutral_citation: string;
  court: string;
  jurisdiction: string;
  year: number | null;
  url: string;
  canlii_db: string;
  canlii_case_id: string;
  language: string;
  source: AuthoritySource | "";
}

export interface ParseReferenceResult {
  kind: ReferenceKind;
  message: string;
  fields: ParsedReferenceFields;
  url_derived: boolean;
  search_url: string;
  /** An authority already saved with the same CanLII ids or neutral citation. */
  existing: AuthoritySummary | null;
}

export const PINPOINT_ROLES: { value: PinpointRole; label: string }[] = [
  { value: "supporting", label: "Supporting" },
  { value: "adverse", label: "Adverse" },
  { value: "limiting", label: "Limiting" },
  { value: "distinguishing", label: "Distinguishing" },
];

export function attachPinpoint(code: string, pinpointId: number, body: Record<string, unknown>) {
  return api<AuthorityUse>(`proceedings/${code}/pinpoints/${pinpointId}/uses`, {
    method: "POST",
    body: JSON.stringify(body),
  });
}

/** Read a pasted CanLII link or citation on the server (offline: nothing is fetched). */
export function parseReference(code: string, text: string) {
  return api<ParseReferenceResult>(`proceedings/${code}/authorities/parse-reference`, {
    method: "POST",
    body: JSON.stringify({ text }),
  });
}

export function addCaseNote(code: string, authorityId: number, body: string) {
  return api<AuthorityDetail>(`proceedings/${code}/authorities/${authorityId}/case-notes`, {
    method: "POST",
    body: JSON.stringify({ body }),
  });
}

export function updateCaseNote(code: string, noteId: number, body: string) {
  return api<AuthorityDetail>(`proceedings/${code}/authority-notes/${noteId}`, {
    method: "PATCH",
    body: JSON.stringify({ body }),
  });
}

export function deleteCaseNote(code: string, noteId: number) {
  return api<AuthorityDetail>(`proceedings/${code}/authority-notes/${noteId}`, { method: "DELETE" });
}

/** The id of the authority that already exists, when a create/PATCH was refused as a duplicate (409). */
export function duplicateOf(e: unknown): number | null {
  if (e instanceof ApiError && e.status === 409) {
    const id = Number(e.data?.existing_id);
    return Number.isFinite(id) && id > 0 ? id : null;
  }
  return null;
}
