import { api } from "@caseorg/api-client/api";
import type { PersonBrief } from "@caseorg/ui/people/api";

export interface CaseRole {
  id: number;
  role: string;
  role_label: string;
  title: string;
  side: "ours" | "opposing" | "neutral" | "unknown";
  connection: "participant" | "outside";
  status: "proposed" | "confirmed";
  valid_from: string | null;
  valid_to: string | null;
  is_current: boolean;
  note: string;
  person: PersonBrief;
  firm: PersonBrief | null;
  acts_for: { id: number; name: string; role_label: string }[];
}

export type CaseRoleInput = Partial<Omit<CaseRole, "person" | "firm" | "acts_for" | "id" | "role_label" | "is_current">> & {
  party_id?: number;
  firm_id?: number | null;
  acts_for?: number[];
};

const base = (code: string) => `proceedings/${encodeURIComponent(code)}/case-roles`;

export const caseRolesApi = {
  list: (code: string, filter: { role?: string; exclude?: string }) =>
    api<CaseRole[]>(`${base(code)}?${new URLSearchParams(filter as Record<string, string>)}`),
  add: (code: string, body: CaseRoleInput) => api<CaseRole>(base(code), { method: "POST", body: JSON.stringify(body) }),
  update: (code: string, id: number, body: CaseRoleInput) =>
    api<CaseRole>(`${base(code)}/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
  remove: (code: string, id: number) => api<void>(`${base(code)}/${id}`, { method: "DELETE" }),
};

export const OTHER_ROLE_OPTIONS = [
  { value: "witness", label: "Witness" },
  { value: "expert", label: "Expert" },
  { value: "custodian", label: "Custodian (records came from them)" },
  { value: "professional", label: "Professional or other involved" },
  { value: "mentioned", label: "Mentioned only" },
  { value: "other", label: "Other" },
];

export const ROLE_SIDE_OPTIONS = [
  { value: "ours", label: "Our side" },
  { value: "opposing", label: "Opposing" },
  { value: "neutral", label: "Neutral" },
  { value: "unknown", label: "Not known" },
];

export const CONNECTION_OPTIONS = [
  { value: "participant", label: "Took part" },
  { value: "outside", label: "Outside (only talked about)" },
];
