import type { SharedEvidenceRow } from "@caseorg/api-client/linkedCases";

type Use = { direction: string; direction_label: string };

/** "Supports", "Contradicts", "Context for": read together with the claim's number after it. */
export const useWords = (use: Use) => (use.direction === "context" ? "Context for" : use.direction_label);

/** The quiet line under a title: why it is the same item, then anything to know about the other case's one. */
export const sharedLine = (row: SharedEvidenceRow, other: string) => [
  row.basis_label,
  ...new Set(row.there.flatMap((t) => t.flags)),
  row.other_version && `${other} has another version`,
].filter(Boolean).join(" · ");

/** Where the other case's item is and how it got there: "Copy sent to C3 on 18 Dec 2026, where it is EV-0004." */
export function whereThere(there: SharedEvidenceRow["there"][number], other: string, date: (iso: string) => string) {
  const on = there.copied_at ? ` on ${date(there.copied_at)}` : "";
  return there.basis === "copy_sent"
    ? `${there.basis_label}${on}, where it is ${there.label}.`
    : `${there.basis_label}${on}. In ${other} it is ${there.label}.`;
}
