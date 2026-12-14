import { api } from "@caseorg/api-client/api";

export type PersonKind = "person" | "organization";

export interface PersonBrief {
  party_id: number;
  name: string;
  short_name: string;
  kind: PersonKind;
}

export interface Identifier {
  id: number;
  kind: string;
  kind_label: string;
  value: string;
  label: string;
  is_contact: boolean;
  source: string;
  verified: boolean;
  note: string;
}

export interface Address {
  id: number;
  kind: string;
  kind_label: string;
  /** Case code when the address is for one case only (e.g. an address for service). */
  proceeding: string | null;
  line1: string;
  line2: string;
  city: string;
  region: string;
  postal_code: string;
  country: string;
  valid_from: string | null;
  valid_to: string | null;
  source: string;
  note: string;
}

export interface PersonLink {
  id: number;
  kind: string;
  kind_label: string;
  /** "out": this person is <kind> the other (director of Acme). "in": the other is <kind> this one. */
  direction: "out" | "in";
  other: PersonBrief;
  description: string;
  valid_from: string | null;
  valid_to: string | null;
  note: string;
}

export interface Person extends PersonBrief {
  /** Set when this record was merged into another one (that one's id). */
  merged_into?: number | null;
  notes: string;
  identifiers: Identifier[];
  addresses: Address[];
  links: PersonLink[];
}

export interface SimilarPerson extends PersonBrief {
  score: number;
}

const p = (id: number) => `people/${id}`;
const json = (method: string, body: unknown) => ({ method, body: JSON.stringify(body) });

export const peopleApi = {
  search: (q: string, kind?: PersonKind, proceeding?: string) =>
    api<PersonBrief[]>(
      `people?${new URLSearchParams({
        q,
        ...(kind ? { kind } : {}),
        ...(proceeding ? { proceeding } : {}),
      })}`,
    ),
  create: (body: { name: string; kind: PersonKind; short_name?: string; proceeding?: string; create_new?: boolean }) =>
    api<Person>("people", json("POST", body)),
  get: (id: number, proceeding?: string) =>
    api<Person>(`${p(id)}${proceeding ? `?${new URLSearchParams({ proceeding })}` : ""}`),
  addIdentifier: (id: number, body: Partial<Identifier>) => api<Identifier>(`${p(id)}/identifiers`, json("POST", body)),
  updateIdentifier: (id: number, iid: number, body: Partial<Identifier>) =>
    api<Identifier>(`${p(id)}/identifiers/${iid}`, json("PATCH", body)),
  deleteIdentifier: (id: number, iid: number) => api<void>(`${p(id)}/identifiers/${iid}`, { method: "DELETE" }),
  addAddress: (id: number, body: Partial<Address>) => api<Address>(`${p(id)}/addresses`, json("POST", body)),
  updateAddress: (id: number, aid: number, body: Partial<Address>) =>
    api<Address>(`${p(id)}/addresses/${aid}`, json("PATCH", body)),
  deleteAddress: (id: number, aid: number) => api<void>(`${p(id)}/addresses/${aid}`, { method: "DELETE" }),
  addLink: (id: number, body: Partial<PersonLink> & { other_party_id: number }) =>
    api<PersonLink>(`${p(id)}/links`, json("POST", body)),
  updateLink: (id: number, lid: number, body: Partial<PersonLink>) =>
    api<PersonLink>(`${p(id)}/links/${lid}`, json("PATCH", body)),
  deleteLink: (id: number, lid: number) => api<void>(`${p(id)}/links/${lid}`, { method: "DELETE" }),
  merge: (id: number, body: { into: number; note?: string; dry_run?: boolean }) =>
    api<MergeResult>(`${p(id)}/merge`, json("POST", body)),
  merges: (id: number) => api<MergeRecord[]>(`${p(id)}/merges`),
  undoMerge: (mergeId: number) => api<MergeResult>(`people/merges/${mergeId}/undo`, { method: "POST" }),
};

/** Rows of one kind that a merge moved (or left where they were, with why). */
export interface MergeRows {
  model: string;
  what: string;
  count: number;
  why?: string;
}

export interface MergeResult {
  id: number | null;
  moved: MergeRows[];
  left: MergeRows[];
  alias_added?: boolean;
  dry_run?: boolean;
}

export interface MergeRecord {
  id: number;
  kind: "merge" | "undo";
  kind_label: string;
  at: string;
  by: string;
  kept: { party_id: number; name: string };
  merged: { party_id: number; name: string };
  moved: MergeRows[];
  left: MergeRows[];
  note: string;
  undone: boolean;
}

export const CONTACT_KINDS = [
  { value: "email", label: "Email" },
  { value: "phone", label: "Phone" },
  { value: "website", label: "Website" },
  { value: "alias", label: "Other name (alias)" },
  { value: "other", label: "Other" },
];

export const CONTACT_LABELS = [
  { value: "", label: "—" },
  { value: "work", label: "Work" },
  { value: "home", label: "Home" },
  { value: "mobile", label: "Mobile" },
  { value: "other", label: "Other" },
];

export const ADDRESS_KINDS = [
  { value: "residential", label: "Residential" },
  { value: "business", label: "Business" },
  { value: "registered", label: "Registered office" },
  { value: "records", label: "Records office" },
  { value: "mailing", label: "Mailing" },
  { value: "service", label: "Address for service" },
  { value: "other", label: "Other" },
];

export const LINK_KINDS = [
  { value: "director", label: "Director of" },
  { value: "officer", label: "Officer of" },
  { value: "employee", label: "Employee of" },
  { value: "shareholder", label: "Shareholder of" },
  { value: "owner", label: "Owner of" },
  { value: "partner", label: "Partner in" },
  { value: "parent", label: "Parent company of" },
  { value: "subsidiary", label: "Subsidiary of" },
  { value: "affiliate", label: "Affiliate of" },
  { value: "agent", label: "Agent of" },
  { value: "spouse", label: "Spouse or partner of" },
  { value: "family", label: "Family member of" },
  { value: "other", label: "Connected to" },
];

export function addressLine(a: Address): string {
  return [a.line1, a.line2, a.city, a.region, a.postal_code, a.country].filter(Boolean).join(", ");
}
