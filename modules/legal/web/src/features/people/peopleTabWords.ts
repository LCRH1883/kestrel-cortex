/**
 * People & things view tabs: Everyone, Parties, Witnesses (people in this case) and Places & things (its own screen).
 * Pure, so node --test runs it. Address key: ?tab=parties|witnesses on the People screen.
 */

export type PeopleTab = "everyone" | "parties" | "witnesses";

export const PEOPLE_TABS: { key: PeopleTab; label: string; title: string }[] = [
  { key: "everyone", label: "Everyone", title: "Everyone with a role in this case" },
  { key: "parties", label: "Parties", title: "Parties to the claim" },
  { key: "witnesses", label: "Witnesses", title: "Witnesses, whether recorded as a party or a case role" },
];

interface Roles {
  roles: { source: "party" | "case_role"; role: string; case: { code: string } }[];
}

export function peopleTab(value: string | null): PeopleTab {
  return PEOPLE_TABS.some((t) => t.key === value) ? (value as PeopleTab) : "everyone";
}

/** Whether a person belongs on a tab. A non-party witness recorded as a party counts as a witness, not a party. */
export function inPeopleTab(person: Roles, tab: PeopleTab, caseCode?: string): boolean {
  if (tab === "everyone") return true;
  const roles = caseCode ? person.roles.filter((r) => r.case.code === caseCode) : person.roles;
  if (tab === "witnesses") return roles.some((r) => r.role === "witness");
  return roles.some((r) => r.source === "party" && r.role !== "witness");
}

export function peopleTabCounts(people: readonly Roles[], caseCode?: string): Record<PeopleTab, number> {
  const count = (tab: PeopleTab) => people.filter((p) => inPeopleTab(p, tab, caseCode)).length;
  return { everyone: people.length, parties: count("parties"), witnesses: count("witnesses") };
}
