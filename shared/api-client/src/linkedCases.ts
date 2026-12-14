import { api } from "./api";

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
  uses?: {
    id: number;
    target: { kind: "claim" | "proposition"; local_id: string; title: string };
    direction: string;
    direction_label: string;
    quote: string;
    page: number | null;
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

export interface UseInLinkedResult {
  used: string[];
  already: string[];
  missing: string[];
  warnings: Record<string, string[]>;
}

const enc = encodeURIComponent;
const base = (code: string) => `proceedings/${enc(code)}/linked-cases`;

export const linkedCasesKey = (code: string) => ["linked-cases", code] as const;
export const itemInLinkedKey = (code: string, label: string) => ["evidence-linked-cases", code, label] as const;

export const linkedCasesApi = {
  list: (code: string) => api<CaseLink[]>(base(code)),
  create: (code: string, body: { code: string; kind?: string; note?: string }) =>
    api<CaseLink>(base(code), { method: "POST", body: JSON.stringify(body) }),
  update: (code: string, id: number, body: { kind?: string; note?: string }) =>
    api<CaseLink>(`${base(code)}/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
  remove: (code: string, id: number) => api<void>(`${base(code)}/${id}`, { method: "DELETE" }),
  /** How the linked cases use this item; 404 when this case can't see it. */
  itemUse: (code: string, label: string) =>
    api<LinkedCaseUse[]>(`proceedings/${enc(code)}/evidence/${enc(label)}/linked-cases`),
  /** Approve these items (as approved here) for a linked case. */
  useIn: (code: string, target: string, labels: string[]) =>
    api<UseInLinkedResult>(`proceedings/${enc(code)}/evidence-to-linked-case`, {
      method: "POST",
      body: JSON.stringify({ case: target, labels }),
    }),
};
