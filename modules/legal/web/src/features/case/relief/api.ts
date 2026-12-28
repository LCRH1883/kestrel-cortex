import { api, type ClaimSide } from "@caseorg/api-client/api";
import type { SideDef, SideDraft } from "../parties/PartySides";

export interface ReliefSides {
  sought_by: ClaimSide;
  against: ClaimSide;
}

/** One remedy asked for in the case. No linked claims = general relief. */
export interface ReliefItem {
  id: number;
  local_id: string;
  kind: string;
  kind_label: string;
  wording: string;
  amount: string | null;
  currency: string;
  status: "sought" | "abandoned" | "granted" | "granted_part" | "refused";
  status_label: string;
  order: number;
  /** How the amount is worked out, kept apart from the wording. */
  calculation: string;
  notes: string;
  claims: { local_id: string; title: string }[];
  sides: ReliefSides;
  /** Other parties' answers recorded so far. */
  answered: number;
}

export interface ReliefBody {
  kind?: string;
  wording?: string;
  amount?: string | null;
  currency?: string;
  status?: string;
  calculation?: string;
  notes?: string;
  claims?: string[];
}

export const RELIEF_KINDS = [
  { value: "general_damages", label: "General damages" },
  { value: "special_damages", label: "Special damages" },
  { value: "aggravated_damages", label: "Aggravated damages" },
  { value: "punitive_damages", label: "Punitive damages" },
  { value: "declaration", label: "Declaration" },
  { value: "injunction", label: "Injunction" },
  { value: "specific_performance", label: "Specific performance" },
  { value: "accounting", label: "Accounting" },
  { value: "interest", label: "Interest" },
  { value: "costs", label: "Costs" },
  { value: "other", label: "Other" },
];

export const RELIEF_STATUSES = [
  { value: "sought", label: "Sought" },
  { value: "abandoned", label: "Abandoned" },
  { value: "granted", label: "Granted" },
  { value: "granted_part", label: "Granted in part" },
  { value: "refused", label: "Refused" },
];

export const RELIEF_SIDES: SideDef<keyof ReliefSides>[] = [
  { key: "sought_by", label: "Sought by", role: "plaintiff", joinder: false },
  { key: "against", label: "Against", role: "defendant", joinder: true },
];

const base = (code: string) => `proceedings/${encodeURIComponent(code)}/relief`;
const json = (method: string, body: unknown) => ({ method, body: JSON.stringify(body) });

export const reliefApi = {
  list: (code: string, filter: { claim?: string; scope?: "general" | "linked" } = {}) => {
    const q = new URLSearchParams(Object.entries(filter).filter(([, v]) => v) as [string, string][]).toString();
    return api<ReliefItem[]>(`${base(code)}${q ? `?${q}` : ""}`);
  },
  create: (code: string, body: ReliefBody) => api<ReliefItem>(base(code), json("POST", body)),
  update: (code: string, id: string, body: ReliefBody) => api<ReliefItem>(`${base(code)}/${encodeURIComponent(id)}`, json("PATCH", body)),
  remove: (code: string, id: string) => api<void>(`${base(code)}/${encodeURIComponent(id)}`, { method: "DELETE" }),
  setSide: (code: string, id: string, relation: string, body: SideDraft) =>
    api<ReliefItem>(`${base(code)}/${encodeURIComponent(id)}/parties`, json("PUT", { relation, ...body })),
  reorder: (code: string, order: string[]) => api<ReliefItem[]>(`${base(code)}/reorder`, json("POST", { order })),
};

/** All relief queries of a case start with this, so one invalidation refreshes every list. */
export const reliefKey = (code: string) => ["relief", code] as const;

export function amountText(r: Pick<ReliefItem, "amount" | "currency">): string {
  if (r.amount === null) return "";
  const n = Number(r.amount);
  return `${r.currency || ""} ${n.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`.trim();
}
