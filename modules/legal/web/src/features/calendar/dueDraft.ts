/** A date to do something by, and where it comes from, as the forms hold it (court_calendar/due.py checks it again). No React. */

export interface DueDraft {
  /** "" = nobody has said yet. */
  basis: "" | "court" | "worked_out" | "none";
  due: string;
  /** The day a worked-out date was counted from, and how. */
  from: string;
  note: string;
  /** With no date: what starts the time, e.g. "After costs are assessed". */
  starts: string;
}

export const EMPTY_DUE: DueDraft = { basis: "", due: "", from: "", note: "", starts: "" };

/** What is missing, or null. */
export function dueProblem(d: DueDraft): string | null {
  if (d.basis === "court" && !d.due) return "Give the date written in the order.";
  if (d.basis !== "worked_out") return null;
  if (!d.due) return "Give the date you worked out.";
  if (!d.from) return "Give the day you counted from.";
  return d.note.trim() ? null : "Say how you worked it out.";
}

/** Only what goes with the chosen answer is sent; the rest is cleared. */
export const dueBody = (d: DueDraft) => ({
  due_basis: d.basis,
  due_date: d.basis === "none" ? null : d.due || null,
  due_counted_from: d.basis === "worked_out" ? d.from || null : null,
  due_basis_note: d.basis === "worked_out" ? d.note.trim() : "",
  trigger_event: d.starts.trim(),
});
