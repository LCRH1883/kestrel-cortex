/** Wording for what a case's records say about its people. Pure functions. */

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const count = (n: number, one: string, many = `${one}s`) => `${n.toLocaleString("en-CA")} ${n === 1 ? one : many}`;
const capital = (words: string) => words.charAt(0).toUpperCase() + words.slice(1);

export interface MessageCounts {
  emails: number;
  letters: number;
  chat_messages: number;
}

/** What they sent; messages they only received are said apart. */
export const messagesSent = (m: MessageCounts) => m.emails + m.letters + m.chat_messages;

/** "2 emails, 1 letter, 3 chat messages". */
export function messageWords(m: MessageCounts): string {
  const parts = [
    m.emails ? count(m.emails, "email") : "",
    m.letters ? count(m.letters, "letter") : "",
    m.chat_messages ? count(m.chat_messages, "chat message") : "",
  ].filter(Boolean);
  return parts.join(", ") || "No messages sent";
}

/** The kind of record a "last mentioned" date comes from. */
export const LAST_KIND: Record<string, string> = {
  event: "Event", testimony: "Transcript", document: "File", letter: "Letter", email: "Email", chat: "Chat",
};

/** A date as far as it is known: "Apr 2024" from "2024-04", "2024" from "2024", else `day` writes it. */
export function knownDate(date: string, day: (iso: string) => string): string {
  const [year, month, rest] = date.split("-");
  if (rest) return day(date);
  return month ? `${MONTHS[Number(month) - 1]} ${year}` : year;
}

/** How many records of each kind tie someone to the case. */
export type Tied = Partial<Record<
  "took_part" | "wrote" | "received" | "witness" | "account" | "testimony" | "testimony_theirs" | "message" | "linked", number>>;

/** "Took part in 3 events · gave 1 account"; "" when nothing is linked. */
export function tiedWords(t: Tied): string {
  const parts = [
    t.took_part && `took part in ${count(t.took_part, "event")}`,
    t.wrote && `wrote in ${count(t.wrote, "event")}`,
    t.received && `received in ${count(t.received, "event")}`,
    t.witness && `witness to ${count(t.witness, "event")}`,
    t.account && (t.account === 1 ? "gave 1 account" : `gave accounts of ${count(t.account, "event")}`),
    t.testimony && count(t.testimony, "testimony excerpt"),
    t.testimony_theirs && `${count(t.testimony_theirs, "excerpt")} the other side marked`,
    t.message && `${count(t.message, "message")} of theirs used`,
    t.linked && (t.linked === 1 ? "you linked 1 claim" : `you linked ${count(t.linked, "claim")}`),
  ].filter(Boolean) as string[];
  return capital(parts.join(" · "));
}

/** Several reasons as one phrase: "Took part in this event, gave an account of this event". */
export const reasonWords = (reasons: string[]) =>
  reasons.map((r, i) => (i ? r.charAt(0).toLowerCase() + r.slice(1) : r)).join(", ");

/** The line under a statement: "Testified 18 Sep 2025", "Account given 4 Apr 2024". */
export function statementWords(s: { kind: string; date: string | null }, day: (iso: string) => string): string {
  if (s.kind === "transcript") return s.date ? `Testified ${day(s.date)}` : "Transcript, no date";
  return s.date ? `Account given ${day(s.date)}` : "Account, no date";
}
