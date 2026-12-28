import type { Proceeding } from "@caseorg/api-client/api";

/** The Court and title form. */
export interface CourtValues {
  label: string;
  title: string;
  title_from_parties: boolean;
  court: string;
  registry: string;
  court_file_number: string;
  code: string;
  status: string;
}

export function courtValues(p: Proceeding): CourtValues {
  return {
    label: p.label, title: p.title, title_from_parties: !p.title_is_custom, court: p.court, registry: p.registry,
    court_file_number: p.court_file_number, code: p.code, status: p.status,
  };
}

/** How many fields differ from what is saved. A title built from the parties is not typed, so it never counts. */
export function changedFields(saved: CourtValues, now: Partial<CourtValues>): number {
  return (Object.keys(saved) as (keyof CourtValues)[]).filter((key) => {
    if (!(key in now) || (key === "title" && now.title_from_parties)) return false;
    return typeof saved[key] === "boolean" ? saved[key] !== !!now[key] : String(saved[key]).trim() !== String(now[key] ?? "").trim();
  }).length;
}
