/** One list of everything in a case's correspondence: messages, letters written here, letters attached to email. No React. */
import { personText, type Attachment, type MessageRow } from "./types.ts";

export type CorrWay = "draft" | "outgoing" | "incoming" | "internal" | "between" | "";
export type CorrSection = "Letters" | "Email" | "Other correspondence";

interface Base {
  /** Unique in the list; for a message or a written letter also its address on the screen. */
  key: string;
  section: CorrSection;
  way: CorrWay;
  /** The direction or stage in a word: "Sent", "Received", "Draft". */
  wayText: string;
  who: string;
  subject: string;
  /** The quiet line under the subject: the first sentence of what was written. */
  second: string;
  /** The day on the letter or in the sender's own clock, "2024-05-10"; "" when there is none. */
  day: string;
  /** For the date order. */
  at: number | null;
  label: string;
  attachments: number;
  thread: number;
}
export type AttachedLetter = Pick<Attachment, "label" | "filename" | "path" | "version" | "kind">;
export type CorrRow = Base & (
  | { kind: "message"; message: MessageRow }
  | { kind: "written" }
  | { kind: "attached"; email: MessageRow; file: AttachedLetter }
);

const WAY_TEXT: Record<CorrWay, string> = {
  draft: "Draft", outgoing: "Sent", incoming: "Received", internal: "To self", between: "Between others", "": "Not known",
};
const KIND_WORDS: Record<string, string> = { chat: "Chat message", fax: "Fax", other: "Other" };

const time = (iso: string | null) => {
  const n = iso ? Date.parse(iso) : NaN;
  return Number.isNaN(n) ? null : n;
};
const way = (direction = ""): CorrWay =>
  direction === "outgoing" || direction === "incoming" || direction === "internal" ? direction : "";

export function messageCorrRow(m: MessageRow): CorrRow {
  const w = way(m.direction);
  return {
    kind: "message", message: m, key: m.label, label: m.label,
    section: m.type === "letter" ? "Letters" : m.type === "email" ? "Email" : "Other correspondence",
    way: w, wayText: WAY_TEXT[w],
    who: w === "outgoing"
      ? `To ${m.to.map(personText).join(", ") || "(no recipient)"}`
      : m.from.map(personText).join(", ") || "(no sender)",
    subject: m.subject || "(no subject)",
    second: [KIND_WORDS[m.type], m.first_line].filter(Boolean).join(" · "),
    day: m.sent_at_reported.slice(0, 10), at: time(m.sent_at) ?? time(m.sent_at_reported),
    attachments: m.attachment_count, thread: m.thread_count,
  };
}

export function writtenCorrRow(r: {
  key: string; title: string; channel?: string; way: CorrWay; stage?: string; who: string; secondary: string; date: string | null;
}): CorrRow {
  return {
    kind: "written", key: r.key, label: "", way: r.way, wayText: r.stage || WAY_TEXT[r.way],
    section: !r.channel || r.channel === "letter" ? "Letters" : r.channel === "email" ? "Email" : "Other correspondence", who: r.who,
    subject: r.title || "(no subject)", second: r.secondary, day: r.date ?? "", at: time(r.date), attachments: 0, thread: 0,
  };
}

/** The server returns parent messages to reach their letters. List only rows of the requested type. */
export function filteredMailRows(mail: MessageRow[], type: string, includeAttachments: boolean): CorrRow[] {
  return [
    ...mail.filter((m) => !type || m.type === type).map(messageCorrRow),
    ...(includeAttachments && (!type || type === "letter") ? mail.flatMap(attachedCorrRows) : []),
  ];
}

/** Letters found among an email's attachments: rows of their own, with a way back to the email. */
export function attachedCorrRows(email: MessageRow): CorrRow[] {
  const mail = messageCorrRow(email);
  return (email.attached_letters ?? []).map((file) => ({
    ...mail, kind: "attached", email, file, key: `${email.label}:${file.path}`, label: file.label, section: "Letters",
    subject: file.filename || file.label, second: "", attachments: 0, thread: 0,
  }));
}

/** Newest first, with drafts that have no date on top and other undated items last. */
export function byDate(rows: CorrRow[], newestFirst: boolean): CorrRow[] {
  const rank = (r: CorrRow) => (r.at !== null ? 1 : r.kind === "written" ? 0 : 2);
  return rows.map((r, i) => ({ r, i })).sort((a, b) =>
    rank(a.r) - rank(b.r)
    || (newestFirst ? (b.r.at ?? 0) - (a.r.at ?? 0) : (a.r.at ?? 0) - (b.r.at ?? 0))
    || a.i - b.i).map(({ r }) => r);
}

/** What the list can be sorted and filtered by; the names are its column headings. */
export const CORR_FIELDS: Record<string, (r: CorrRow) => string | number | null> = {
  Direction: (r) => r.wayText,
  "From or to": (r) => r.who.replace(/^To /, ""),
  Subject: (r) => r.subject,
  Date: (r) => r.day || null,
  Label: (r) => r.label,
  From: (r) => (r.kind === "message" ? r.message.from.map(personText).join(", ") : ""),
  To: (r) => (r.kind === "message" ? r.message.to.map(personText).join(", ") : ""),
  Attachments: (r) => r.attachments,
  Thread: (r) => r.thread,
  Email: (r) => (r.kind === "attached" ? r.email.label : ""),
  Details: (r) => r.second,
};

/** The next row the arrow keys open: a letter inside an email opens elsewhere, so the keys pass over it. */
export function stepRow(rows: CorrRow[], from: number, step: 1 | -1): number {
  for (let i = from + step; i >= 0 && i < rows.length; i += step) if (rows[i].kind !== "attached") return i;
  return from;
}
