/** The tabs of Lawyers and of Witnesses & others, kept pure so they can be tested without a browser. */
export type RoleTab = "all" | "now" | "past" | "witness" | "expert" | "other" | "nostatement";

export const ROLE_TABS: Record<"lawyers" | "people", { key: RoleTab; label: string }[]> = {
  lawyers: [{ key: "all", label: "All" }, { key: "now", label: "Acting now" }, { key: "past", label: "No longer acting" }],
  people: [
    { key: "all", label: "All" }, { key: "witness", label: "Witnesses" }, { key: "expert", label: "Experts" }, { key: "other", label: "Others" },
    { key: "nostatement", label: "No statement yet" },
  ],
};

/** `statements`: how many transcripts and sourced accounts they have; unknown while it loads, and then in no such tab. */
export function inRoleTab(r: { role: string; is_current: boolean }, tab: RoleTab, statements?: number): boolean {
  if (tab === "nostatement") return statements === 0;
  if (tab === "all") return true;
  if (tab === "now") return r.is_current;
  if (tab === "past") return !r.is_current;
  if (tab === "other") return r.role !== "witness" && r.role !== "expert";
  return r.role === tab;
}

/** Whether an entry holds the words typed: the name, the description, the notes or a claim they are tied to. */
export function matchesRole(r: { title: string; note: string; person: { name: string } }, q: string,
  claims: { local_id: string; title: string }[] = []): boolean {
  const words = q.trim().toLocaleLowerCase();
  return !words || [r.person.name, r.title, r.note, ...claims.map((c) => `${c.local_id} ${c.title}`)].some((x) => x.toLocaleLowerCase().includes(words));
}
