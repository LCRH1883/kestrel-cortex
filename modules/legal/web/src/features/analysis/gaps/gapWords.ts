import type { GapRow, GapType } from "../insights/types";
import type { GapState } from "./api";

/** Short words of the missing-evidence list. Pure, for tests. */

/** A gap type as its chip says it; the full wording stays on hover and in the filter. */
export const GAP_SHORT: Record<GapType, string> = {
  unsupported_premise: "No source",
  contested_premise: "Challenged",
  unsupported_element: "Nothing shows it",
  missing_authority: "No authority",
  unverified_authority: "Law not checked",
  unknown_date: "No date",
  unprocessed_document: "Not read yet",
  provenance: "Same origin?",
  missing_binder: "Not in binder",
  missing_document: "To obtain",
  other: "Other",
};

/** The gap in one sentence: the message without the reminder after its dash (shown in full beside the list). */
export function shortGap(message: string): string {
  const cut = message.split(" — ")[0].trim();
  return /[.?!]$/.test(cut) || cut === message ? cut : `${cut}.`;
}

/** Task states the server counts as open (core tasks: Task.OPEN_STATUSES). */
const OPEN = ["todo", "in_progress", "waiting"];

/** How many gaps each tab holds, read from the list of all of them. */
export function stateCounts(rows: Pick<GapRow, "task">[]): Record<GapState, number> {
  const working = rows.filter((r) => r.task && OPEN.includes(r.task.status)).length;
  return {
    open: rows.filter((r) => !r.task).length + working,
    tasked: working,
    not_pursued: rows.filter((r) => r.task?.status === "not_pursued").length,
    all: rows.length,
  };
}
