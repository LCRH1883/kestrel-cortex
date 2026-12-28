// Mirrors server/correspondence/api.py.
import type { RunSummary } from "@caseorg/api-client/api";
import { formatDate } from "@caseorg/ui/time/zoneTime.ts";

export interface Person {
  name: string;
  address: string;
}

export interface MessageRow {
  label: string;
  type: string;
  subject: string;
  /** The first sentence the sender wrote, never quoted text; "" when there is none or it could not be read. */
  first_line?: string;
  from: Person[];
  to: Person[];
  sent_at: string | null;
  sent_at_reported: string;
  sent_at_raw: string;
  attached_letters?: Pick<Attachment, "label" | "filename" | "path" | "version" | "kind">[];
  attachment_count: number;
  thread_count: number;
  parse_status: ParseStatus | "";
  derived: boolean;
  in_evidence?: boolean;
  /** "outgoing" when you sent it. */
  direction?: string;
}

export interface MessagePage {
  filter_type?: string;
  notice?: string;
  count: number;
  offset: number;
  limit: number;
  results: MessageRow[];
}

export type ParseStatus = "parsed" | "partial" | "blocked" | "unsupported" | "failed";

export interface BinderLocationSummary {
  binder: string;
  edition: number;
  volume: number;
  tab: string;
  leaf: number;
  printed_label: string;
  frozen: boolean;
  source_page: number | null;
}

export interface ChildInfo {
  label: string;
  title: string;
  version: number;
  kind: string;
  media_type: string;
  size: number;
  sha256: string;
  extraction: RunSummary | null;
  occurrence: number;
  binder_locations?: BinderLocationSummary[];
}

export interface MimePartRow {
  path: string;
  parent: string | null;
  content_type: string;
  content_type_detected: string;
  disposition: string;
  filename: string;
  filename_raw: string;
  content_id: string;
  charset: string;
  transfer_encoding: string;
  size: number | null;
  sha256: string;
  role: "body_text" | "body_html" | "attachment" | "inline" | "embedded_message" | "other";
  note: string;
  child: ChildInfo | null;
}

export interface Attachment extends ChildInfo {
  is_letter?: boolean;
  path: string;
  role: MimePartRow["role"];
  filename: string;
}

export interface TextBlock {
  id: number;
  order: number;
  segment: "header" | "body" | "quote" | "signature";
  part: string;
  start: number | null;
  end: number | null;
  text: string;
}

export interface Occurrence {
  acquisition_id: number;
  original_filename: string;
  received_from: string;
  imported_at: string;
  derivation: string;
  derivation_label: string;
  native: boolean;
  archive_locator: string;
  container_label: string | null;
  retrieval_method: string;
  parser_warnings: string[];
}

export interface Defect {
  path: string;
  defect: string;
  detail: string;
}

export interface MessageDetail {
  label: string;
  title: string;
  type: string;
  subject: string;
  sent_at: string | null;
  sent_at_reported: string;
  sent_at_raw: string;
  date_precision: string;
  tz_offset_minutes: number | null;
  received_at: string | null;
  deemed_received_date?: string | null;
  deemed_received_note?: string;
  deemed_received_rolled?: boolean;
  /** The day it was sent, in the receipt settings' time zone. */
  sent_date?: string | null;
  in_evidence?: boolean;
  /** Evidence copies made by Mark as evidence (EV-), newest first. */
  evidence_copies?: string[];
  direction: string;
  custodian: string;
  message_id: string;
  message_id_raw: string | null;
  in_reply_to: string;
  references: string[];
  parse_status: ParseStatus;
  parse_status_label: string;
  parse_message: string;
  parser_version: string;
  defects: Defect[];
  participants: {
    role: "from" | "sender" | "to" | "cc" | "bcc" | "reply_to";
    display_name: string;
    address: string;
    party: { id: number; name: string } | null;
    party_verified: boolean;
  }[];
  headers: [string, string][];
  native: {
    version: number;
    original_name: string;
    kind: string;
    media_type: string;
    size: number;
    sha256: string;
    stored_at: string;
    has_reading_copy?: boolean;
    page_count?: number | null;
  };
  binder_locations?: BinderLocationSummary[];
  occurrences: Occurrence[];
  parts: MimePartRow[];
  attachments: Attachment[];
  text: { run_id: number | null; blocks: TextBlock[] };
  has_html: boolean;
}

export interface ConversationView {
  label: string;
  conversation_id?: string | null;
  messages: {
    label: string;
    subject: string;
    from: Person[];
    sent_at: string | null;
    sent_at_reported: string;
    message_id: string;
    attachment_count: number;
    current: boolean;
  }[];
  links: {
    source: string;
    target: string | null;
    missing_reference: string | null;
    type: "reply" | "forward" | "related";
    basis: "header" | "provider" | "heuristic";
    confidence: number;
    confirmed: boolean;
    note: string;
  }[];
  missing: { reference: string; note: string }[];
}

export interface FamilyNode extends ChildInfo {
  path: string;
  role: string;
  filename: string;
  same_bytes_as: string[];
  children: FamilyNode[];
}

export interface FamilyView {
  label: string;
  parents: { label: string; title: string; locator: string; role: string }[];
  children: FamilyNode[];
}


export function personText(p: Person) {
  return p.name || p.address || "(unknown)";
}

/** "2024-05-04T08:30:00+09:00" -> "4 May 2024, 08:30 (+09:00)": the sender's own clock, never converted. */
export function reportedDate(iso: string, raw?: string): string {
  if (!iso) return raw ? `“${raw}” (unreadable)` : "No date";
  const m = iso.match(/^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2})(?::\d{2})?(?:\.\d+)?(Z|[+-]\d{2}:\d{2})?$/);
  if (!m) return iso;
  const zone = m[3] ? (m[3] === "Z" ? "UTC" : m[3]) : "zone unknown";
  return `${formatDate(m[1])}, ${m[2]} (${zone})`;
}

export function bytes(n: number | null | undefined) {
  if (n == null) return "–";
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(0)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}
