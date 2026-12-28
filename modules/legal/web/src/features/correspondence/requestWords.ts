/** What was asked for in a letter or email, in words: open, answered in part, closed, or past its deadline. No React. */
export type RequestRow = {
  id: number;
  origin_id: number;
  origin_subject: string;
  /** The email it was asked in; "" for a letter written here. */
  email_label: string;
  origin_direction: string;
  subject: string;
  /** Who asks; "" on rows from before this was recorded. */
  asked_by: "you" | "them" | "";
  responsible_party: string;
  asked_on: string;
  deadline: string | null;
  deadline_source: string;
  status: "open" | "partial" | "closed";
  status_label: string;
  actor: string;
  created_at: string;
};

export interface RequestState {
  tone: "ok" | "warn" | "bad" | "info";
  text: string;
}

const passed = (r: Pick<RequestRow, "status" | "deadline">, today: string) => r.status !== "closed" && !!r.deadline && r.deadline < today;

/** `today` is a plain date, "2026-12-25". A request answered in part and late says both. */
export function requestState(r: Pick<RequestRow, "status" | "status_label" | "deadline">, today: string): RequestState {
  if (r.status === "closed") return { tone: "ok", text: r.status_label };
  if (passed(r, today)) return { tone: "bad", text: r.status === "partial" ? "Overdue, answered in part" : "Overdue" };
  return { tone: "warn", text: r.status_label };
}

/** Who asks. An old row on something you sent is yours; on anything else nobody knows, so it stays "". */
export const whoAsks = (r: Pick<RequestRow, "asked_by" | "origin_direction">): RequestRow["asked_by"] =>
  r.asked_by || (r.origin_direction === "outgoing" ? "you" : "");

const GROUPS = [
  { key: "you", title: "Waiting for them" }, { key: "them", title: "Waiting for you" }, { key: "", title: "Who asked is not set" },
] as const;

/** Open requests by whose turn it is, in the order given; empty groups are left out. */
export function requestGroups<T extends Pick<RequestRow, "asked_by" | "origin_direction">>(rows: T[]): { title: string; rows: T[] }[] {
  return GROUPS.map((g) => ({ title: g.title, rows: rows.filter((r) => whoAsks(r) === g.key) })).filter((g) => g.rows.length);
}

/** "Asked by you · Dana Example has to answer · 21 May 2024": the quiet line of a request. */
export function askedLine(r: Pick<RequestRow, "asked_by" | "origin_direction" | "responsible_party">): string {
  const who = whoAsks(r);
  return [who === "you" ? "Asked by you" : who === "them" ? "Asked by them" : "", `${r.responsible_party} has to answer`].filter(Boolean).join(" · ");
}

export interface RequestMark {
  kind: "overdue" | "them" | "you" | "unset" | "maybe";
  text: string;
}

/** The marks of one message or letter, most urgent first: late, asked of you, asked by you. Closed ones say nothing. */
export function requestMarks(rows: Pick<RequestRow, "asked_by" | "origin_direction" | "status" | "deadline">[], today: string): RequestMark[] {
  const open = rows.filter((r) => r.status !== "closed");
  const late = open.filter((r) => passed(r, today)).length;
  const by = (who: RequestRow["asked_by"]) => open.filter((r) => whoAsks(r) === who).length;
  const things = (n: number) => (n === 1 ? "something" : `${n} things`);
  const [them, you, unset] = [by("them"), by("you"), by("")];
  return [
    ...(late ? [{ kind: "overdue" as const, text: `${late} overdue` }] : []),
    ...(them ? [{ kind: "them" as const, text: `Asks you for ${things(them)}` }] : []),
    ...(you ? [{ kind: "you" as const, text: `You asked for ${things(you)}` }] : []),
    ...(unset ? [{ kind: "unset" as const, text: unset === 1 ? "Open request" : `${unset} open requests` }] : []),
  ];
}

/** A hint, not a request: what the wording of a message suggests. */
export const maybeMark: RequestMark = { kind: "maybe", text: "May ask for something" };

export const maybeTitle = (asked_by: "you" | "them") =>
  asked_by === "you" ? "You may have asked for something" : "This may ask you for something";

/** Requests by the row they belong to: an email by its label, a letter by its key on the screen. */
export function requestsByRow<T extends Pick<RequestRow, "email_label" | "origin_id">>(rows: T[]): Map<string, T[]> {
  const out = new Map<string, T[]>();
  for (const r of rows) {
    const key = r.email_label || `letter-${r.origin_id}`;
    out.set(key, [...(out.get(key) ?? []), r]);
  }
  return out;
}
