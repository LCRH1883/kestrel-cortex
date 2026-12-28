import { api } from "@caseorg/api-client/api";
import type { PersonKind } from "@caseorg/ui/people/api";

/** One thing a person is in one case: a party to the claim, or a case role (lawyer, witness …). */
export interface RoleInCase {
  source: "party" | "case_role";
  id: number;
  case: { code: string; label: string };
  role: string;
  role_label: string;
  title: string;
  side: string;
  side_label: string;
  status: string;
  status_label: string;
  connection: string;
  connection_label: string;
  acts_for: string[];
  firm: string;
  is_current: boolean;
}

export interface PersonAcross {
  party_id: number;
  name: string;
  short_name: string;
  kind: PersonKind;
  roles: RoleInCase[];
}

export interface Option {
  value: string;
  label: string;
}

export interface PeopleAcross {
  people: PersonAcross[];
  /** Id of a record merged into one of these people -> that person's id, so an old address still opens. */
  merged?: Record<string, number>;
  cases: { code: string; label: string }[];
  roles: Option[];
  sides: Option[];
}

/** The person with this id, or the one that record was merged into. */
export const personOf = (all: PeopleAcross | undefined, id: number | string | undefined) =>
  all?.people.find((p) => p.party_id === (all.merged?.[String(id)] ?? Number(id)));

export interface PeopleFilter {
  q: string;
  case: string;
  role: string;
  side: string;
  kind: string;
}

export interface ChatSender {
  name: string;
  phone: string;
  messages: number;
  by: string;
  by_label: string;
}

export interface ChatAppearance {
  label: string;
  title: string;
  platform: string;
  platform_label: string;
  messages: number;
  first_at: string | null;
  last_at: string | null;
  senders: ChatSender[];
  mentions: { confirmed: number; candidate: number };
  months: { month: string; messages: number }[];
}

export interface CaseAppearances {
  code: string;
  label: string;
  role: string;
  chats: ChatAppearance[];
  messages: number;
  mentions: { confirmed: number; candidate: number };
}

export const peopleAcrossApi = {
  list: (filter: Partial<PeopleFilter>) => {
    const params = new URLSearchParams();
    for (const [k, v] of Object.entries(filter)) if (v) params.set(k, v);
    const s = params.toString();
    return api<PeopleAcross>(`people/across-cases${s ? `?${s}` : ""}`);
  },
  appearances: (partyId: number, caseCode?: string) =>
    api<{ cases: CaseAppearances[] }>(
      `people/${partyId}/chat-appearances${caseCode ? `?${new URLSearchParams({ case: caseCode })}` : ""}`,
    ),
};
