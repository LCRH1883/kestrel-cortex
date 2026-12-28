// The words for what the records say about two accounts side by side. Worked out by the server
// (core/caseorg_core/chronology/date_compare.py, account_marks.py); whether two accounts agree is a person's judgement.

export type DateMarkKind = "same_date" | "different_date" | "different_time" | "less_exact" | "approximate";

/** How one recorded date compares with another. */
export interface DateMark {
  mark: DateMarkKind | null;
  days_apart: number | null;
  hint: "check_time_zone" | null;
}

export interface SideMarks {
  date: DateMarkKind | null;
  days_apart: number | null;
  hint: "check_time_zone" | null;
  file: "different_version" | null;
  page: "shared_passage" | "same_page" | null;
  /** Something is recorded on this side only. */
  only: "left" | "right" | null;
}

export interface MarkWords {
  label: string;
  tone: "warn" | "info" | "neutral";
  detail: string;
  title: string;
}

const BOTH_RIGHT = "These can both be right";

export const MARK_HELP: { label: string; tone: MarkWords["tone"]; help: string }[] = [
  { label: "Different date", tone: "warn", help: "No day fits both dates. The days between the nearest two are counted." },
  { label: "Different time", tone: "warn", help: "The same day, at another time." },
  { label: "Less exact date", tone: "neutral", help: "One date is less exact, such as “March 2024” and “18 March 2024”. These can both be right." },
  { label: "Approximate date", tone: "neutral", help: "One side says “about”, so it is not called a different date." },
  { label: "Same date", tone: "neutral", help: "The same day, month, year or range." },
  { label: "Different file version", tone: "neutral", help: "Both rest on the same file, in different versions. The words may still be the same." },
  { label: "Same page", tone: "neutral", help: "Both rest on the same page of the same file version." },
  { label: "Shared passage", tone: "neutral", help: "Both rest on the same saved passage." },
  { label: "Only here", tone: "info", help: "Nothing is recorded on the other side. That does not mean it did not happen." },
];

export const NOTHING_RECORDED = "Nothing is recorded here. That does not mean it did not happen";
export const ONLY_HERE: MarkWords = {
  label: "Only here", tone: "info", detail: "", title: "Nothing is recorded on the other side. That does not mean it did not happen",
};

const DATE_LABEL: Record<DateMarkKind, string> = {
  same_date: "Same date", different_date: "Different date", different_time: "Different time",
  less_exact: "Less exact date", approximate: "Approximate date",
};
const FILE_LABEL = "Different file version";
const PAGE_LABEL = { shared_passage: "Shared passage", same_page: "Same page" };

const help = (label: string) => MARK_HELP.find((m) => m.label === label)!;
const daysApart = (n: number) => `${n.toLocaleString("en")} ${n === 1 ? "day" : "days"} apart`;

/** The mark itself and a short line under it; null when there is nothing to say. */
export function markWords(m: SideMarks): MarkWords | null {
  if (m.only) return ONLY_HERE;
  const differs = m.date === "different_date" || m.date === "different_time";
  // A difference in the date comes first, then the file; what is the same goes in the line under it.
  const label = differs ? DATE_LABEL[m.date!] : m.file ? FILE_LABEL : m.date ? DATE_LABEL[m.date] : m.page ? PAGE_LABEL[m.page] : null;
  if (!label) return null;
  const detail = [
    m.date === "different_date" && m.days_apart ? daysApart(m.days_apart) : "",
    m.hint ? "Check time zone" : "",
    m.date === "less_exact" && !m.hint && label !== FILE_LABEL ? BOTH_RIGHT : "",
    m.date && label === FILE_LABEL ? DATE_LABEL[m.date] : "",
    m.file && label !== FILE_LABEL ? FILE_LABEL : "",
    m.page && label !== PAGE_LABEL[m.page] ? PAGE_LABEL[m.page] : "",
  ].filter(Boolean).join(". ");
  const { tone, help: title } = help(label);
  return { label, tone, detail, title };
}

/** An account's date beside its event's. An account that gives the event's own date needs no mark. */
export function dateMarkWords(m: DateMark | null | undefined): MarkWords | null {
  if (!m?.mark || m.mark === "same_date") return null;
  return markWords({ date: m.mark, days_apart: m.days_apart, hint: m.hint, file: null, page: null, only: null });
}

/** Whether "Only show differences" keeps it. */
export const isDifference = (m: SideMarks) =>
  !!m.only || !!m.file || m.date === "different_date" || m.date === "different_time";
