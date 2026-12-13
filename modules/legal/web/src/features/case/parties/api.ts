import { api } from "@caseorg/api-client/api";

export type PartyKind = "person" | "organization";
export type PartyStatus = "proposed" | "named" | "added" | "removed";

export interface PartyReference {
  model: string;
  label: string;
  count: number;
}

export interface CaseParty {
  id: number;
  party_id: number;
  name: string;
  short_name: string;
  short_name_raw: string;
  kind: PartyKind;
  role: string;
  role_label: string;
  side: "ours" | "opposing" | "neutral";
  order: number;
  status: PartyStatus;
  added_on: string | null;
  removed_on: string | null;
  representative: string;
  notes: string;
  party_notes: string;
  other_roles: { id: number; role: string; role_label: string; status: PartyStatus }[];
  other_cases: { code: string; label: string; role_label: string }[];
  references: PartyReference[];
}

export interface SimilarParty {
  party_id: number;
  name: string;
  kind: PartyKind;
  score: number;
  cases?: string[];
}

export interface NewPartySpec {
  party_id?: number;
  create_new?: boolean;
  include_other_cases?: boolean;
  name?: string;
  short_name?: string;
  kind: PartyKind;
  role: string;
  side: string;
}

const base = (code: string) => `proceedings/${encodeURIComponent(code)}/parties`;

export const partiesApi = {
  list: (code: string) => api<CaseParty[]>(base(code)),
  add: (code: string, spec: NewPartySpec) =>
    api<{ added_id: number }>(base(code), { method: "POST", body: JSON.stringify(spec) }),
  update: (code: string, id: number, changes: Partial<CaseParty>) =>
    api<CaseParty>(`${base(code)}/${id}`, { method: "PATCH", body: JSON.stringify(changes) }),
  remove: (code: string, id: number, removedOn?: string) =>
    api<{ result: "removed" | "deleted" }>(`${base(code)}/${id}/remove`, {
      method: "POST",
      body: JSON.stringify(removedOn ? { removed_on: removedOn } : {}),
    }),
  restore: (code: string, id: number) => api<CaseParty>(`${base(code)}/${id}/restore`, { method: "POST" }),
  similar: (name: string, kind?: string, proceeding?: string) =>
    api<SimilarParty[]>(
      `parties/similar?${new URLSearchParams({
        name,
        ...(kind ? { kind } : {}),
        ...(proceeding ? { proceeding } : {}),
      })}`,
    ),
};

export const ROLE_OPTIONS = [
  { value: "plaintiff", label: "Plaintiff", group: "Plaintiffs", side: "ours" },
  { value: "defendant", label: "Defendant", group: "Defendants", side: "opposing" },
  { value: "petitioner", label: "Petitioner", group: "Petitioners", side: "ours" },
  { value: "respondent", label: "Respondent", group: "Respondents", side: "opposing" },
  { value: "plaintiff_cc", label: "Plaintiff by counterclaim", group: "Plaintiffs by counterclaim", side: "opposing" },
  { value: "defendant_cc", label: "Defendant by counterclaim", group: "Defendants by counterclaim", side: "ours" },
  { value: "third_party", label: "Third party", group: "Third parties", side: "opposing" },
  // Witnesses are not parties to the claim: they are added under People in this case (case roles).
] as const;

export const KIND_OPTIONS = [
  { value: "person", label: "Person" },
  { value: "organization", label: "Organization" },
];

export const SIDE_OPTIONS = [
  { value: "ours", label: "Our side" },
  { value: "opposing", label: "Opposing" },
  { value: "neutral", label: "Neutral" },
];

export const STATUS_LABEL: Record<PartyStatus, string> = {
  proposed: "Proposed",
  named: "Named",
  added: "Added by amendment",
  removed: "Removed",
};
