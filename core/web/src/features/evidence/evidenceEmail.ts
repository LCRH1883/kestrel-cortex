import type { ReviewFlag } from "@caseorg/api-client/api";
import { currentDateStyle, styleDate } from "@caseorg/ui/time/zoneTime.ts";

export interface EmailPerson {
  display_name: string;
  address: string;
}

export interface EvidenceEmail {
  label: string;
  title: string;
  subject: string;
  thread_id: string;
  thread_count: number;
  version: number;
  sent_at: string | null;
  /** The sender's own clock as ISO 8601 with its original offset; empty when the Date header is missing or unreadable. */
  sent_at_reported: string;
  /** The Date header exactly as received. */
  sent_at_raw: string;
  from: EmailPerson[];
  to: EmailPerson[];
  attachment_count: number;
  source_label: string | null;
  parse_status: string;
  flags: ReviewFlag[];
}

export interface EmailDetail extends EvidenceEmail {
  cc: EmailPerson[];
  body_text: string;
  attachments: { path: string; filename: string; media_type: string; label: string | null; version: number | null }[];
}

export const subject = (item: EvidenceEmail) => item.subject || item.title || "(No subject)";
export const sender = (item: EvidenceEmail) => item.from[0]?.display_name || item.from[0]?.address || "Unknown sender";

const REPORTED = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}:\d{2})(?::\d{2})?(?:\.\d+)?(Z|[+-]\d{2}:\d{2})?$/;

/** "3 May 2024": the day on the sender's own clock, never converted. */
export function sentDay({ sent_at_reported: iso }: Pick<EvidenceEmail, "sent_at_reported">) {
  const m = REPORTED.exec(iso);
  return m ? styleDate(Number(m[1]), Number(m[2]), Number(m[3])) : iso ? iso : "No date";
}

/** "3 May 2024, 16:05 (-07:00)": the sender's own clock with its offset, or the header as received if unreadable. */
export function sentText(item: Pick<EvidenceEmail, "sent_at_reported" | "sent_at_raw">) {
  const m = REPORTED.exec(item.sent_at_reported);
  if (!m) return item.sent_at_reported || (item.sent_at_raw ? `“${item.sent_at_raw}” (unreadable)` : "No date");
  const zone = m[5] ? (m[5] === "Z" ? "UTC" : m[5]) : "zone unknown";
  return `${sentDay(item)}${currentDateStyle() === "D MMM YYYY" ? "," : ""} ${m[4]} (${zone})`;
}

export type EmailTab = "all" | "threads" | "attachments";

/** How many conversations there are; an email with no replies is a conversation of one. */
export const threadCount = (rows: Pick<EvidenceEmail, "thread_id">[]) => new Set(rows.map((r) => r.thread_id)).size;

export function addresses(people: EmailPerson[]) {
  return people.map(({ display_name, address }) =>
    display_name && address && display_name !== address ? `${display_name} <${address}>` : display_name || address,
  ).filter(Boolean).join(", ");
}

/** Keep the active sort for both the first message in each thread and its replies. */
export function threadRows<T extends { thread_id: string }>(rows: T[], grouped: boolean) {
  if (!grouped) return rows;
  const groups = new Map<string, T[]>();
  for (const row of rows) {
    const group = groups.get(row.thread_id);
    if (group) group.push(row);
    else groups.set(row.thread_id, [row]);
  }
  return Array.from(groups.values()).flat();
}

export const selectionKey = (row: Pick<EvidenceEmail, "label" | "version">) =>
  JSON.stringify([row.label, row.version]);

export function previewWarning(status: string) {
  switch (status) {
    case "parsed": return "";
    case "partial": return "The preview may be incomplete. Check the original email.";
    case "blocked": return "The preview is blocked. The email may be encrypted or too complex to display.";
    case "unsupported": return "Preview is unavailable for this email format.";
    default: return "The email could not be fully read. Check the original file.";
  }
}
