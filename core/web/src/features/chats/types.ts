// Mirrors core/caseorg_core/chats/api.py.

export type Platform = "whatsapp" | "sms" | "teams" | "kakao" | "other";
export type SourceStatus = "pending" | "ready" | "needs_review" | "failed";
export type DateOrder = "" | "ymd" | "dmy" | "mdy";
export type MessageKind =
  | "text"
  | "media"
  | "media_missing"
  | "system"
  | "deleted"
  | "call"
  | "location"
  | "poll"
  | "contact";
export type Direction = "" | "sent" | "received";
export type Precision = "second" | "minute";
export type TzStatus = "ok" | "ambiguous" | "nonexistent" | "unparsed";
export type RunStatus = "pending" | "running" | "ready" | "needs_review" | "failed" | string;

export interface ChatWarning {
  code: string;
  message: string;
  count?: number;
}

export interface ChatSourceSummary {
  label: string;
  version: number;
  title: string;
  platform: Platform;
  platform_label: string;
  status: SourceStatus;
  status_label: string;
  message_count: number;
  coverage_start: string | null;
  coverage_end: string | null;
  timezone: string;
  timezone_confirmed: boolean;
  /** Number of warnings in the list; the detail replaces this with the list itself. */
  warnings: number;
}

export interface FormatProfile {
  key: string;
  label: string;
  platform: Platform;
}

export interface ParseSettingsUsed {
  parser_version: string;
  profile_key: string;
  timezone: string;
  date_order: DateOrder;
  self_name: string;
  member_name: string;
  encoding: string;
  spec_sha256: string;
}

export interface ParseRow {
  id: number;
  generation: number;
  status: RunStatus;
  error: string;
  finished_at: string | null;
}

export interface Participant {
  name: string;
  phone: string;
  is_self: boolean;
  message_count: number;
  first_at: string | null;
  last_at: string | null;
}

export interface ChatStats {
  date_order?: DateOrder;
  date_reason?: string;
  encoding?: string;
  lines?: number;
  unrecognised?: number;
  participants?: number;
  meta?: Record<string, unknown>;
  counterparts?: Record<string, unknown>;
  other_text_members?: string[];
  media_referenced?: number;
  media_missing?: number;
}

export interface ChatDetail extends Omit<ChatSourceSummary, "warnings"> {
  item_title: string;
  profile_key: string;
  date_order: DateOrder;
  self_name: string;
  member_name: string;
  warnings: ChatWarning[];
  stats: ChatStats;
  flags: { code: string; label: string }[];
  original: { name: string; sha256: string; size: number; media_type: string };
  working_copy: { sha256: string; size: number } | null;
  parse: null | {
    id: number;
    generation: number;
    status: RunStatus;
    error: string;
    finished_at: string | null;
    current: boolean;
    settings: ParseSettingsUsed | null;
  };
  parses: ParseRow[];
  pending: boolean;
  participants: Participant[];
  attachments_linked: number;
  profiles: FormatProfile[];
}

export interface MediaRef {
  name: string;
  present?: boolean | null;
}

export interface ChatMessage {
  seq: number;
  block_id: number;
  sent_at: string | null;
  sent_local: string | null;
  sent_raw: string;
  precision: Precision;
  tz_status: TzStatus;
  sender: string;
  phone: string;
  direction: Direction;
  kind: MessageKind;
  body: string;
  edited: boolean;
  media: MediaRef[];
  lines: [number, number];
  bytes: [number, number];
  raw_sha256: string;
}

export interface MessagePage {
  generation: number | null;
  total: number;
  has_before: boolean;
  has_after: boolean;
  messages: ChatMessage[];
}

export interface OriginalLines {
  original_sha256: string;
  member_name: string;
  member_sha256: string;
  encoding: string | null;
  line_count: number;
  lines: { no: number; text: string; bytes: [number, number] }[];
}

/** Fields of PATCH settings and POST preview. */
export interface ChatSettings {
  timezone: string;
  timezone_confirmed: boolean;
  date_order: DateOrder;
  self_name: string;
  profile_key: string;
  member_name: string;
  title: string;
}

export interface PreviewResult {
  profile_key: string;
  scores: Record<string, number>;
  encoding: string;
  date_order: DateOrder;
  date_ambiguous: boolean;
  date_reason: string;
  warnings: ChatWarning[];
  meta: Record<string, unknown>;
  senders: Record<string, number>;
  messages: {
    seq: number;
    sent_raw: string;
    sent_at: string | null;
    sent_local: string | null;
    sender: string;
    direction: Direction;
    kind: MessageKind;
    body: string;
    lines: [number, number];
  }[];
}
