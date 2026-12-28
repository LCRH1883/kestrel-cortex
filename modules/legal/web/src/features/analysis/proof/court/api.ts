// Relief and court rulings on the proof map: reads and link writes (server: analysis/api_court.py).
// Rows are links only. A ruling's words, document and pinpoint live on the order term in Applications.

import { api, apiDelete } from "@caseorg/api-client/api";

export type CourtTargetKind = "claim" | "element" | "prop" | "inference" | "relief";
export interface CourtTarget {
  kind: CourtTargetKind;
  id: number;
}
type Review = "proposed" | "reviewed" | "rejected";

interface LinkRow {
  id: number;
  target: CourtTarget & { label: string };
  note: string;
  review_status: Review;
  revision: number;
}
export interface BasisRow extends LinkRow {
  relief: string;
  kind: "legal" | "factual";
}
export interface RulingLinkRow extends LinkRow {
  term_id: number;
}

export interface ReliefRecord {
  id: number;
  local_id: string;
  wording: string;
  kind_label: string;
  amount: string;
  status: string;
  calculation: string;
  claims: { id: number; local_id: string; title: string }[];
  bases: BasisRow[];
}

export interface RulingRecord {
  id: number;
  /** Null for an order made without an application. */
  application_id: number | null;
  kind_label: string;
  /** False for an observation, which is not a decision and can never go on the map. */
  decided: boolean;
  exact_text: string;
  where: string | null;
  context: string;
  /** What the ruling still needs before it can go on a map, in words. */
  missing: string | null;
  source_version_id: number | null;
  source_page: number | null;
  source_paragraph: string;
  scope: string;
  links: RulingLinkRow[];
}

export interface CourtRecords {
  relief: ReliefRecord[];
  rulings: RulingRecord[];
}

/** Which kind of link a row is; also its path. */
export type CourtLinkPath = "relief-bases" | "ruling-links";

const P = (code: string) => `proceedings/${code}/analysis`;
const json = (method: string, body: unknown): RequestInit => ({ method, body: JSON.stringify(body) });

export const courtApi = {
  records: (code: string) => api<CourtRecords>(`${P(code)}/court-records`),
  addBasis: (code: string, body: { relief: string; target: CourtTarget; note?: string }) =>
    api<BasisRow>(`${P(code)}/relief-bases`, json("POST", body)),
  addRulingLink: (code: string, body: { term_id: number; target: CourtTarget; note?: string }) =>
    api<RulingLinkRow>(`${P(code)}/ruling-links`, json("POST", body)),
  update: (code: string, path: CourtLinkPath, id: number, body: { revision: number; note?: string; review_status?: Review }) =>
    api<LinkRow>(`${P(code)}/${path}/${id}`, json("PATCH", body)),
  remove: (code: string, path: CourtLinkPath, id: number) => apiDelete(`${P(code)}/${path}/${id}`),
};

export const courtKey = (code: string) => ["court-records", code] as const;
