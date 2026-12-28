/** Reply dates in words: who must reply to a court document, by when, and where the date comes from. No React. */
import type { CourtDateItem, ReplyBasis } from "../calendar/api";
import type { ProceduralEventRow } from "./types";

/** How a date reads: its own day ("2027-01-06"), the text to show ("6 Jan 2027"), and today's day. */
export interface DayWords {
  day: (row: CourtDateItem) => string;
  text: (row: CourtDateItem) => string;
  today: string;
}

const OPEN = new Set(["scheduled", "tentative"]);
export const isOpen = (row: Pick<CourtDateItem, "status">) => OPEN.has(row.status);

/** Each document's reply dates: the open ones first, soonest first, then the answered ones, newest first. */
export function repliesByDocument(rows: CourtDateItem[], day: DayWords["day"]): Map<number, CourtDateItem[]> {
  const found = new Map<number, CourtDateItem[]>();
  for (const row of rows) {
    if (!row.reply_to || !(isOpen(row) || row.status === "completed")) continue;
    found.set(row.reply_to.id, [...(found.get(row.reply_to.id) ?? []), row]);
  }
  for (const list of found.values()) {
    list.sort((a, b) => Number(isOpen(b)) - Number(isOpen(a))
      || (isOpen(a) ? 1 : -1) * day(a).localeCompare(day(b)) || a.id - b.id);
  }
  return found;
}

/** "You" is our side; anyone else goes by name; "" when nobody was named. */
export const replier = (row: Pick<CourtDateItem, "reply_party">) =>
  !row.reply_party ? "" : row.reply_party.side === "ours" ? "You" : row.reply_party.name;

/**
 * Where the date comes from. `label` is the letter or document to link after the words. A passed date is never called
 * late or in default: whether it is, is not for the app to say.
 */
export function sourceWords(row: Pick<CourtDateItem, "basis" | "source_label">): { text: string; label: string } {
  const label = row.source_label ?? "";
  switch (row.basis) {
    case "court": return { text: label ? "Set by the court," : "Set by the court", label };
    case "document": return { text: label ? "Written in" : "Written in a document", label };
    case "agreed": return { text: label ? "Agreed," : "Agreed", label };
    case "worked_out": return { text: label ? "Worked out from" : "Worked out by a person", label };
    default: return { text: label ? "From" : "Source not recorded", label };
  }
}

export interface ReplyWords {
  state: "open" | "passed" | "done";
  main: string;
  /** Before the source on the second line. */
  who: string;
  /** False when the second line needs no source: the reply was given. */
  source: boolean;
}

export function replyWords(row: CourtDateItem, { day, text, today }: DayWords): ReplyWords {
  const who = replier(row);
  const start = who ? `${who}: ` : "";
  const cap = (s: string) => (who ? s : s[0].toUpperCase() + s.slice(1));
  if (row.status === "completed") {
    return { state: "done", main: start + cap("replied"), who: `Reply was due ${text(row)}`, source: false };
  }
  if (day(row) < today) return { state: "passed", main: `Reply date passed ${text(row)}`, who, source: true };
  return { state: "open", main: `${start}${cap("reply by")} ${text(row)}`, who: "", source: true };
}

/* ---------------------------------------------------------------- the window */

export const REPLY_BASES: { value: Exclude<ReplyBasis, "">; label: string }[] = [
  { value: "court", label: "The court set it" },
  { value: "document", label: "It is written in a document or letter" },
  { value: "agreed", label: "The parties agreed on it" },
  { value: "worked_out", label: "Someone worked it out" },
];

export const NOT_CHECKED = "The app does not check this date. Check it with the court rules or a lawyer.";

export interface ReplyDraft {
  party: number | null;
  due: string;
  basis: ReplyBasis;
  note: string;
  from: string;
  /** The recorded step the starting day comes from. */
  event: number | null;
}

/** What is missing, or null. The server checks the same again. */
export function replyProblem(d: ReplyDraft): string | null {
  if (!d.due) return "Give the reply date.";
  if (!d.basis) return "Say where this date comes from.";
  if (d.basis !== "worked_out") return null;
  if (!d.note.trim()) return "Give the rule used.";
  return d.from ? null : "Give the day it was counted from.";
}

/**
 * What is sent. Only a worked-out date keeps a starting day. A date with a clock time (added in the calendar) keeps
 * that time while its day is unchanged; a new day is a whole day.
 */
export function replyBody(familyId: number, d: ReplyDraft, wasDue?: string): Record<string, unknown> {
  const worked = d.basis === "worked_out";
  return {
    reply_to: familyId,
    reply_party: d.party,
    ...(d.due === wasDue ? {} : { start_at: `${d.due}T00:00`, end_at: null, all_day: true }),
    basis: d.basis,
    basis_note: d.note.trim(),
    counted_from: worked ? d.from : null,
    counted_event: worked ? d.event : null,
  };
}

export interface StartingDay {
  event: number;
  day: string;
  label: string;
}

const STARTS = new Set(["served", "received", "filed", "pronounced", "entered", "issued"]);

/** The recorded days a reply date can be counted from: service first, each day once for each step. */
export function startingDays(events: ProceduralEventRow[], format: (day: string) => string): StartingDay[] {
  const found: StartingDay[] = [];
  const kinds = [...events].filter((e) => STARTS.has(e.event_kind))
    .sort((a, b) => Number(b.event_kind === "served") - Number(a.event_kind === "served"));
  for (const e of kinds) {
    const served = e.recipients.filter((r) => r.served_on);
    const days = new Map<string, string[]>();
    for (const r of served) days.set(r.served_on!, [...(days.get(r.served_on!) ?? []), r.recipient_name].filter(Boolean));
    if (e.event_date && !days.has(e.event_date)) days.set(e.event_date, []);
    for (const [day, names] of days) {
      found.push({
        event: e.id, day, label: `${e.event_kind_label}${names.length ? ` on ${names.join(", ")}` : ""}, ${format(day)}`,
      });
    }
  }
  return found;
}
