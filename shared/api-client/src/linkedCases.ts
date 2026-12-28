import { api, type EvidenceOrigin } from "./api";

/** The case at the other end of a link. */
export interface LinkedCaseRef {
  id: number;
  code: string;
  label: string;
  title: string;
  court_file_number: string;
  status: string;
}

export interface CaseLink {
  id: number;
  case: LinkedCaseRef;
  kind: string;
  kind_label: string;
  note: string;
  created_at: string | null;
}

export const LINK_KINDS = [
  { value: "", label: "Not stated" },
  { value: "related", label: "Related action" },
  { value: "counterclaim", label: "Counterclaim action" },
  { value: "appeal", label: "Appeal or review" },
  { value: "same_facts", label: "Same facts" },
  { value: "other", label: "Other" },
];

/** How one linked case uses an evidence item (read-only). Detail only when `used`. */
export interface LinkedCaseUse {
  link_id: number;
  case: LinkedCaseRef;
  kind_label: string;
  used: boolean;
  /** The item as the other case has it, and why it is taken for the same one ("Same file", "Copy sent to C3"). */
  matches?: { label: string; basis: string; basis_label: string; other_version: boolean }[];
  uses?: {
    id: number;
    target: { kind: "claim" | "proposition"; local_id: string; title: string };
    direction: string;
    direction_label: string;
    quote: string;
    /** A transcript's lines without the file's line numbers, to show instead of `quote`. */
    words?: string;
    page: number | null;
    /** The item's number in the linked case: its copy there has its own. */
    label: string;
    version: number;
    /** The passage in the linked case, for its read-only reader. */
    anchor_id: number;
    explanation: string;
    positions: { party: string; stance: string; stance_label: string }[];
  }[];
  arguments?: { id: number; claim: string; title: string; side: string; party: string; role: string; status: string }[];
  events?: { event: string; date: string; relation: string; party: string; wording: string; page: number | null }[];
  notes?: { body: string; category: string; resolved: boolean; page: number | null }[];
  tags?: string[];
  /** Plain-language reasons the other case uses the item differently; empty when it doesn't. */
  differs?: string[];
}

/** One use written out in a table cell; `more` says how many others there are. */
export interface SharedUses {
  uses: { direction: string; direction_label: string; target: { kind: "claim" | "proposition"; local_id: string; title: string } }[];
  more: number;
}

/** An item that both linked cases have. */
export interface SharedEvidenceRow {
  label: string;
  title: string;
  kind: string;
  file_name: string;
  basis: string;
  /** Why it is taken for the same item: "Same file", "Copy sent to C3". */
  basis_label: string;
  other_version: boolean;
  here: SharedUses;
  there: (SharedUses & {
    label: string;
    basis: string;
    basis_label: string;
    other_version: boolean;
    copied_at: string | null;
    /** Marks the other case put on it, in words: "Not for court in C3". */
    flags: string[];
  })[];
  /** Plain-language reasons the two cases use it differently. */
  differs: string[];
}

export interface SharedEvidence {
  total: number;
  page: number;
  page_size: number;
  case: { code: string; label: string };
  rows: SharedEvidenceRow[];
}

export type SharedShow = "all" | "differs";

export interface UseInLinkedResult {
  used: string[];
  /** Each copy made, with the number it was given in the other case. */
  sent: { from_label: string; to_label: string; title: string }[];
  already: string[];
  missing: string[];
  warnings: Record<string, string[]>;
}

export interface EvidenceCopySent {
  case_code: string;
  case_label: string;
  label: string;
  title: string;
  created_at: string | null;
}

export interface EvidenceCopiesInfo {
  origin: EvidenceOrigin | null;
  sent_copies: EvidenceCopySent[];
}

const enc = encodeURIComponent;
const base = (code: string) => `proceedings/${enc(code)}/linked-cases`;

export const linkedCasesKey = (code: string) => ["linked-cases", code] as const;
export const itemInLinkedKey = (code: string, label: string) => ["evidence-linked-cases", code, label] as const;
export const sharedEvidenceKey = (code: string, linkId?: number, show?: SharedShow, page?: number) =>
  ["shared-evidence", code, linkId, show, page] as const;
export const itemCopiesKey = (code: string, label: string) => ["evidence-copies", code, label] as const;

export const linkedCasesApi = {
  list: (code: string) => api<CaseLink[]>(base(code)),
  create: (code: string, body: { code: string; kind?: string; note?: string }) =>
    api<CaseLink>(base(code), { method: "POST", body: JSON.stringify(body) }),
  update: (code: string, id: number, body: { kind?: string; note?: string }) =>
    api<CaseLink>(`${base(code)}/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
  remove: (code: string, id: number) => api<void>(`${base(code)}/${id}`, { method: "DELETE" }),
  /** The evidence in both cases of a link. */
  shared: (code: string, linkId: number, show: SharedShow, page: number) =>
    api<SharedEvidence>(`${base(code)}/${linkId}/evidence?show=${show}&page=${page}`),
  /** How the linked cases use this item; 404 when this case can't see it. */
  itemUse: (code: string, label: string) =>
    api<LinkedCaseUse[]>(`proceedings/${enc(code)}/evidence/${enc(label)}/linked-cases`),
  /** Origin provenance and independent copies sent to other cases. */
  itemCopies: (code: string, label: string) =>
    api<EvidenceCopiesInfo>(`proceedings/${enc(code)}/evidence/${enc(label)}/copies`),
  /** Copy these items into a linked case (legacy route; creates independent copies). */
  useIn: (code: string, target: string, labels: string[]) =>
    api<UseInLinkedResult>(`proceedings/${enc(code)}/evidence-to-linked-case`, {
      method: "POST",
      body: JSON.stringify({ case: target, labels }),
    }),
  /** Copy (or move) these items into any active case's separate evidence vault. */
  sendToCase: (
    code: string,
    target: string,
    labels: string[],
    opts?: { include_family?: boolean; move?: boolean },
  ) =>
    api<UseInLinkedResult>(`proceedings/${enc(code)}/send-evidence`, {
      method: "POST",
      body: JSON.stringify({ case: target, labels, ...opts }),
    }),
};
