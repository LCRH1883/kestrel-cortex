import type { DueDraft } from "../calendar/dueDraft.ts";
import { EMPTY_DUE, dueBody, dueProblem } from "../calendar/dueDraft.ts";
import type { DirectOrder, Requirement, RequirementBody, ResultOption } from "./requirementTypes";

/** The Add and Edit window for what an order requires: what it holds, what is missing, and what it sends. No React. */

/** The choice "an order made without an application", beside the results already recorded. */
export const DIRECT = 0;

export interface RequirementDraft {
  /** The result it belongs to; ``DIRECT`` records the order itself first. */
  result: number | null;
  /** For ``DIRECT``: the day it was made and, before the written order arrives, its name and where the words come from. */
  made: string;
  name: string;
  source: string;
  version: number | null;
  page: string;
  paragraph: string;
  text: string;
  summary: string;
  who: number | null;
  due: DueDraft;
  /** The earlier requirement this one changes, and how. */
  changes: number | null;
  how: string;
  task: boolean;
  notes: string;
}

export function draftOf(r: Requirement | null, results: ResultOption[], applicationId: number | null): RequirementDraft {
  if (!r) {
    const result = results.find((x) => x.application && x.application.id === applicationId) ?? (results.length === 1 ? results[0] : undefined);
    return { result: result?.id ?? (results.length ? null : DIRECT), made: "", name: "", source: "provisional_note", version: null, page: "", paragraph: "", text: "", summary: "", who: null, due: EMPTY_DUE,
      changes: null, how: "replaced", task: false, notes: "" };
  }
  return {
    result: r.determination_id, made: "", name: "", source: "", version: r.place.version_id, page: r.place.page ? String(r.place.page) : "",
    paragraph: r.place.paragraph, text: r.text, summary: r.summary, who: r.bound?.id ?? null, changes: null, how: "replaced", task: false, notes: r.notes,
    due: { basis: r.due_basis, due: r.due_date ?? "", from: r.due_counted_from ?? "", note: r.due_basis_note, starts: r.trigger_event },
  };
}

/** What still has to be filled in, or null. The server checks everything again. */
export function problemOf(d: RequirementDraft, results: ResultOption[], editing: boolean): string | null {
  const result = results.find((r) => r.id === d.result);
  const direct = !editing && d.result === DIRECT;
  if (!editing && !direct && !result) return "Choose the result it belongs to.";
  if (!d.text.trim()) return "Copy the exact words of the order.";
  const placed = d.version !== null && (d.page.trim() || d.paragraph.trim());
  if (!editing && result?.written && !placed) return "Choose the order, and give the page or paragraph.";
  if (d.version !== null && !placed) return "Give the page or paragraph.";
  if (d.version === null && (d.page.trim() || d.paragraph.trim())) return "Choose the order that page or paragraph is in.";
  if (direct && d.version === null && !d.name.trim()) return "Choose the order, or give its name if the written order has not arrived.";
  // An older entry may have no answer yet; a new one must have it.
  if (!editing && !d.due.basis) return "Say where the date comes from.";
  return dueProblem(d.due);
}

export function bodyOf(d: RequirementDraft, editing: boolean): RequirementBody {
  return {
    exact_text: d.text.trim(), summary: d.summary.trim(), party_bound_id: d.who, source_version_id: d.version,
    source_page: d.page.trim() || null, source_paragraph: d.paragraph.trim(), ...dueBody(d.due), notes: d.notes.trim(),
    ...(editing ? {} : { make_task: d.task, ...(d.changes ? { changes: { term_id: d.changes, status: d.how } } : {}) }),
  };
}

/** What goes with the body when the order was made without an application. */
export const directOf = (d: RequirementDraft): DirectOrder => ({
  pronounced_on: d.made || null, order_name: d.version === null ? d.name.trim() : "",
  ...(d.version === null ? { source_quality: d.source } : {}),
});
