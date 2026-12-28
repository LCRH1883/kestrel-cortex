import { dueWords } from "@caseorg/ui/time/dueDate.ts";
import { formatDate } from "@caseorg/ui/time/zoneTime.ts";
import type { Requirement } from "./requirementTypes";

/** What the orders require, in words. "Overdue" says only that the date passed and nobody recorded it as done. No React. */

export type Mark = "overdue" | "open" | "today" | "done" | "hold" | "changed";
export interface StateWords {
  tone: "ok" | "warn" | "bad" | "neutral";
  mark: Mark;
  text: string;
  /** A quieter second line. */
  note?: string;
}

/** What a later order did, as a person chose it. */
export const CHANGE_OPTIONS = [
  { value: "extended", label: "More time given" },
  { value: "varied", label: "Changed" },
  { value: "replaced", label: "Replaced" },
  { value: "set_aside", label: "Set aside" },
];
export const changeWord = (status: string) => CHANGE_OPTIONS.find((o) => o.value === status)?.label ?? "Changed";

const capital = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

/** What marking as done sends: one already done keeps its own word ("Satisfied") when only the day or document changes. */
export const doneStatus = (r: Pick<Requirement, "state" | "status">) => (r.state === "done" ? r.status : "complied");

/** The short sentence a person typed, else the exact words. */
export const titleOf = (r: Pick<Requirement, "summary" | "text">) => r.summary || r.text;

/** "page 1, para. 2"; empty when neither is recorded. */
export const placeOf = (r: Pick<Requirement, "place">) =>
  [r.place.page && `page ${r.place.page}`, r.place.paragraph && `para. ${r.place.paragraph}`].filter(Boolean).join(", ");

/** "Consent order, page 1, para. 1" */
export const orderAndPlace = (r: Pick<Requirement, "application" | "order" | "order_name" | "place">) =>
  [r.order?.label ?? (r.application ? "Order not chosen" : r.order_name), placeOf(r)].filter(Boolean).join(", ");

/** Where a requirement opens: beside its application, or by itself when the order was made without one. */
export const requirementPath = (applications: (id?: number) => string, r: Pick<Requirement, "id" | "application">) =>
  `${r.application ? applications(r.application.id) : applications()}?term=${r.id}`;

export function stateOf(r: Requirement, today: string): StateWords {
  const due = dueWords({ due: r.due_date, done: r.state === "done", doneOn: r.done_on, today });
  if (r.state === "done") return { tone: "ok", mark: "done", text: due.text };
  if (r.state === "changed") return { tone: "neutral", mark: "changed", text: changeWord(r.status) };
  if (r.state === "on_hold") return { tone: "neutral", mark: "hold", text: "On hold" };
  // Said by a person; it does not stop the date from passing.
  const said = { appealed: "Under appeal", breach_alleged: "Breach alleged", extended: "Extended", varied: "Varied" }[r.status as string];
  if (due.when === "passed") {
    const quiet = [said, r.bound?.side !== "ours" && "Not recorded as done"].filter(Boolean).join(" · ");
    return { tone: "bad", mark: "overdue", text: due.text, note: quiet || undefined };
  }
  if (due.when === "today") return { tone: "warn", mark: "today", text: "Due today", note: said };
  const waiting = r.due_date || r.trigger_event || r.due_basis !== "none";
  return { tone: "neutral", mark: "open", text: waiting ? "Not done yet" : "Open", note: said };
}

const FROM = { court: "Written in the order", worked_out: "Worked out by a person" } as Record<string, string>;
export const basisWords = (r: Pick<Requirement, "due_basis">) => FROM[r.due_basis] ?? "";

/** The two lines of the Date column. `later` is the requirement that took this one's place. */
export function dateOf(r: Requirement, today: string, later?: Requirement): [main: string, note: string] {
  const day = formatDate(r.due_date);
  if (r.state === "done") {
    const done = r.done_on ? `Done ${formatDate(r.done_on)}` : "Done, day not recorded";
    return day ? [`Due ${day}`, done] : [done, ""];
  }
  if (r.state === "changed")
    return [day ? `Was ${day}` : "No date", later?.due_date ? `Now ${formatDate(later.due_date)}` : ""];
  if (r.due_date) {
    if (r.due_basis === "none") return [day, "Check the date"];
    const due = dueWords({ due: r.due_date, today });
    return [day, due.when === "ahead" ? capital(due.text) : basisWords(r)];
  }
  if (r.trigger_event) return ["No date yet", r.trigger_event];
  return [r.due_basis === "none" ? "No date in the order" : "Date not recorded", ""];
}

export interface Groups {
  ours: Requirement[];
  others: Requirement[];
  /** Done and changed: not counted above. */
  past: Requirement[];
}

/** Our side first, then everyone else; in each: overdue, then by date, then those with no date. */
export function groupsOf(rows: Requirement[]): Groups {
  const order = (a: Requirement, b: Requirement) =>
    Number(b.overdue) - Number(a.overdue) || (a.due_date ?? "9999").localeCompare(b.due_date ?? "9999") || a.id - b.id;
  const current = rows.filter((r) => r.state === "open" || r.state === "on_hold").sort(order);
  return {
    ours: current.filter((r) => r.bound?.side === "ours"),
    others: current.filter((r) => r.bound?.side !== "ours"),
    past: rows.filter((r) => r.state === "done" || r.state === "changed").sort(order),
  };
}

/** "Show 1 done and 1 changed" */
export function pastWords(rows: Requirement[]): string {
  const n = (state: string) => rows.filter((r) => r.state === state).length;
  return [n("done") && `${n("done")} done`, n("changed") && `${n("changed")} changed`].filter(Boolean).join(" and ");
}
