/**
 * Words for a date something is due by: "in 14 days", "today", "Overdue by 14 days", "Done 3 days late".
 *
 * Dates are plain days ("2026-12-25"). `today` comes from the server, in the app's time zone, never from the browser's
 * clock. Nothing here counts a legal period: it only says how far away a day is that a person recorded.
 */

const DAY = 86_400_000;

/** Whole days from one plain date to another; negative when `to` is earlier. */
export function daysBetween(from: string, to: string): number {
  return Math.round((Date.parse(`${to}T00:00:00Z`) - Date.parse(`${from}T00:00:00Z`)) / DAY);
}

export const dayCount = (n: number) => `${n} ${n === 1 ? "day" : "days"}`;

export interface DueWords {
  when: "none" | "ahead" | "today" | "passed" | "done";
  text: string;
}

/**
 * How a due date stands. `passed` gives the words for a date gone by, because they differ: an order's duty is
 * "Overdue by 14 days", but for a letter only the date is known to have passed ("Reply date passed 6 Jan 2027").
 */
export function dueWords({ due, done, doneOn, today, passed = (days) => `Overdue by ${dayCount(days)}` }: {
  due: string | null;
  done?: boolean;
  /** The day it was done, when someone recorded it. */
  doneOn?: string | null;
  today: string;
  passed?: (days: number, due: string) => string;
}): DueWords {
  if (done || doneOn) {
    const late = due && doneOn ? daysBetween(due, doneOn) : 0;
    return { when: "done", text: late > 0 ? `Done ${dayCount(late)} late` : "Done" };
  }
  if (!due) return { when: "none", text: "" };
  const days = daysBetween(today, due);
  if (days < 0) return { when: "passed", text: passed(-days, due) };
  return days === 0 ? { when: "today", text: "today" } : { when: "ahead", text: `in ${dayCount(days)}` };
}
