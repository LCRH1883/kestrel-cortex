import { api } from "@caseorg/api-client/api";

/** A group of parties in one case. Role groups list everyone in a role; custom groups list members. */
export interface PartyGroupRow {
  id: number;
  kind: "role" | "custom";
  role: string;
  name: string;
  defined_term: string;
  parent_id: number | null;
  order: number;
  notes: string;
  /** Current members (proceeding-party ids); removed parties are left out. */
  member_ids: number[];
  /** Claims and relief that choose this group. */
  used_by: number;
}

export interface GroupBody {
  name?: string;
  defined_term?: string;
  notes?: string;
  parent_id?: number | null;
  member_ids?: number[];
}

/** One side of a selection: parties chosen on their own, and whole groups. */
export interface PartySelection {
  party_ids: number[];
  group_ids: number[];
}

export function readPartyFilters(query: URLSearchParams, prefix = ""): PartySelection {
  const ids = (field: string) => query.getAll(prefix + field).map(Number).filter((id) => Number.isSafeInteger(id) && id > 0);
  return { party_ids: ids("party"), group_ids: ids("party_group") };
}

export function appendPartyFilters(query: URLSearchParams, selection?: PartySelection, prefix = "") {
  for (const id of selection?.party_ids ?? []) query.append(prefix + "party", String(id));
  for (const id of selection?.group_ids ?? []) query.append(prefix + "party_group", String(id));
}

export function writePartyFilters(current: URLSearchParams, selection: PartySelection, prefix = "") {
  const next = new URLSearchParams(current);
  next.delete(prefix + "party");
  next.delete(prefix + "party_group");
  appendPartyFilters(next, selection, prefix);
  return next;
}

const base = (code: string) => `proceedings/${encodeURIComponent(code)}/groups`;

export const groupsApi = {
  list: (code: string) => api<PartyGroupRow[]>(base(code)),
  create: (code: string, body: GroupBody) => api<PartyGroupRow>(base(code), { method: "POST", body: JSON.stringify(body) }),
  update: (code: string, id: number, body: GroupBody) =>
    api<PartyGroupRow>(`${base(code)}/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
  remove: (code: string, id: number) => api<void>(`${base(code)}/${id}`, { method: "DELETE" }),
};

export const groupsQueryKey = (code: string) => ["party-groups", code] as const;
