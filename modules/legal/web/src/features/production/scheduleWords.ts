/**
 * Privilege list words: each row's status, what the toolbar allows and why not, the approval dialog, the
 * version picker's lines. Pure functions, testable without a browser. State is always a word (and an icon).
 */
import { formatDate } from "@caseorg/ui/time/zoneTime.ts";
import type { RowState, ScheduleDetail, ScheduleRow, ScheduleSummary } from "./types.ts";

export const ROW_STATUS: Record<RowState, string> = {
  ready: "Ready",
  description_needed: "Description needed",
  claim_changed: "Claim changed",
};

/** The grid's Status words for a row; an approved list's rows are simply "Listed". */
export function rowStatus(row: Pick<ScheduleRow, "state" | "doc_date">, approved: boolean): { state: RowState | "listed"; text: string } {
  if (approved) return { state: "listed", text: "Listed" };
  if (row.state === "ready" && !row.doc_date) return { state: "ready", text: "Ready (no date)" };
  return { state: row.state, text: ROW_STATUS[row.state] };
}

/** The date column: the date, or "Undated" (as the Word copy prints it). */
export const dateWords = (value: string | null) => formatDate(value, "Undated");

export interface Control {
  disabled: boolean;
  reason?: string;
}

/** The toolbar: Approve, Word, PDF, and "New version" in ⋯. */
export function scheduleControls(schedule: ScheduleDetail | undefined, all: ScheduleSummary[]) {
  const none: Control = { disabled: true, reason: "Start the privilege list first." };
  const draft = all.find((s) => !s.approved);
  const newVersion: Control = all.length === 0 ? { disabled: false }
    : draft ? { disabled: true, reason: `Version ${draft.number} is still a draft. Approve it or keep working in it.` }
    : { disabled: false };
  if (!schedule) return { approve: none, word: none, pdf: none, newVersion };
  const notApproved: Control = { disabled: true, reason: "Approve this version first (“I have checked this list”)." };
  const n = schedule.problems.length;
  return {
    approve: schedule.approved ? { disabled: true, reason: `Version ${schedule.number} is already approved.` }
      : n ? { disabled: true, reason: n === 1 ? "Fix the 1 problem first." : `Fix the ${n} problems first.` }
      : { disabled: false },
    word: schedule.approved ? { disabled: false } : notApproved,
    pdf: schedule.approved ? { disabled: false } : notApproved,
    newVersion,
  };
}

/** The approval dialog. */
export function approveWords(schedule: Pick<ScheduleDetail, "number" | "rows">): { title: string; body: string[]; tick: string } {
  const n = schedule.rows.length;
  return {
    title: `Approve version ${schedule.number} of the privilege list?`,
    body: [
      n === 0 ? "The list has no documents." : `The list has ${n} ${n === 1 ? "document" : "documents"}.`,
      "Check each description: it must say what the document is without giving away what is privileged.",
      "An approved version never changes. To change it later, start a new version.",
      "The app does not file or serve the list; every copy is marked “DRAFT — not filed or served”.",
    ],
    tick: "I have checked this list",
  };
}

/** The version picker's line for a version. */
export function versionLine(s: ScheduleSummary): string {
  const rows = `${s.row_count} ${s.row_count === 1 ? "document" : "documents"}`;
  return s.approved ? `Version ${s.number} · approved · ${rows}` : `Version ${s.number} · draft · ${rows}`;
}
