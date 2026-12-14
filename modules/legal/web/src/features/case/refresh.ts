import type { QueryClient } from "@tanstack/react-query";

/**
 * Which screens to refresh after a change on the Case page, so others don't show the old version for the cache's
 * 30 seconds. Each list names the query kinds (first key part) that show the changed data; all are keyed by the
 * case code second. "proceedings" (the case list, which carries each case's parties) has no code.
 */
const SHOWS = {
  /** Who the parties are, their sides, roles and groups. */
  parties: [
    "proceeding", "case-parties", "party-groups", "relief", "claims", "brief", "matrix", "application",
    "applications", "register", "court-timeline", "chronology", "pleadings",
  ],
  /** Pleadings started, rebuilt or filed: register entries, drafts, file number, named parties. */
  pleadings: [
    "pleading-drafts", "pleadings", "register", "court-timeline", "register-paragraphs", "drafts", "proceeding",
    "case-parties",
  ],
  /** Answers to a served pleading: claim positions, paragraph responses, relief and its stances. */
  answers: ["pleading-drafts", "relief", "claims", "brief", "matrix", "register-paragraphs", "register"],
} as const;

export type CaseChange = keyof typeof SHOWS;

export function refreshCase(qc: QueryClient, code: string, ...changes: CaseChange[]): Promise<void> {
  const kinds = new Set<string>(changes.flatMap((c) => SHOWS[c]));
  const withList = changes.includes("parties") || changes.includes("pleadings");
  return qc.invalidateQueries({
    predicate: (q) => {
      const [kind, key] = q.queryKey as unknown[];
      if (kind === "proceedings") return withList;
      return typeof kind === "string" && kinds.has(kind) && key === code;
    },
  });
}
