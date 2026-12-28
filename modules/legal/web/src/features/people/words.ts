/** Wording for the People page: what someone is in each case, and how often they appear. Pure functions. */

export interface RoleWords {
  case: { code: string; label: string };
  role_label: string;
  side: string;
  side_label: string;
  status: string;
  status_label: string;
  is_current: boolean;
}

/** "Plaintiff in Acme dispute · Lawyer (opposing, proposed) in Second dispute". */
export function rolesInWords(roles: RoleWords[]): string {
  return roles
    .map((r) => {
      const notes = [
        r.side && r.side !== "unknown" ? r.side_label.toLowerCase() : "",
        r.status === "proposed" || r.status === "removed" ? r.status_label.toLowerCase() : "",
        r.is_current || r.status === "removed" ? "" : "earlier",
      ].filter(Boolean);
      return `${r.role_label}${notes.length ? ` (${notes.join(", ")})` : ""} in ${r.case.label}`;
    })
    .join(" · ");
}

/** Concise single-case role summary for the People list, e.g. "Lawyer", "Defendant · proposed". */
export function caseRoleSummary(roles: RoleWords[], caseCode?: string): string {
  const scoped = caseCode ? roles.filter((r) => r.case.code === caseCode) : roles;
  const seen = new Set<string>();
  const labels: string[] = [];
  for (const r of scoped) {
    const suffix =
      r.status === "proposed" || r.status === "removed"
        ? ` · ${r.status_label.toLowerCase()}`
        : !r.is_current
          ? " · earlier"
          : "";
    const text = `${r.role_label}${suffix}`;
    if (!seen.has(text)) {
      seen.add(text);
      labels.push(text);
    }
  }
  return labels.join(", ");
}

/** The quiet line under a name: a title, who they act for, their firm, and a state other than settled. */
export function roleNotes(roles: (RoleWords & { title?: string; firm?: string; acts_for?: string[] })[]): string {
  const notes = roles.flatMap((r) => [
    r.title ?? "",
    r.acts_for?.length ? `Acts for ${r.acts_for.join(", ")}` : "",
    r.firm ?? "",
    r.status === "proposed" || r.status === "removed" ? r.status_label : r.is_current ? "" : "Earlier",
  ]).filter(Boolean);
  return [...new Set(notes)].join(" · ");
}

export const plural = (n: number, one: string, many = `${one}s`) => `${n.toLocaleString("en-CA")} ${n === 1 ? one : many}`;

/** "named 3 times, 2 more to review" · "2 possible names to review" · "" when there are none. */
export function namedInWords(mentions: { confirmed: number; candidate: number }): string {
  const { confirmed, candidate } = mentions;
  if (!confirmed && !candidate) return "";
  if (!confirmed) return `${plural(candidate, "possible name")} to review`;
  return `named ${plural(confirmed, "time")}${candidate ? `, ${candidate.toLocaleString("en-CA")} more to review` : ""}`;
}

/** "March 2024" from "2024-03". */
export function monthName(month: string): string {
  const [y, m] = month.split("-").map(Number);
  const names = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
    "November", "December"];
  return names[m - 1] ? `${names[m - 1]} ${y}` : month;
}
