// Mirrors core/caseorg_core/chats/api.py.

import type { AssistLeft } from "./profiles/assistLeftOutWords";
import type { EvidenceUse } from "@caseorg/viewers/pdf/types";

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
  | "contact"
  /** Side-by-side timeline only: a folded Confidential / Ignored section of a private import. */
  | "section";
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
  /** Built-in formats are read-only; copies ("custom-<id>") can be edited. */
  built_in: boolean;
}

export type MarkerKind = "media" | "media_missing" | "deleted" | "call" | "location" | "poll" | "contact";

/** The rules of a format profile, as the parser reads them (parsers/profiles.py). */
export interface ProfileSpec {
  layout: "lines" | "blocks" | "teams_html";
  platform: Platform;
  date_hint: "dmy" | "mdy" | "ymd";
  markers: { match: string; kind: MarkerKind }[];
  edited_marker?: string;
  // lines
  start?: string;
  sender_sep?: string;
  strip_leading?: string;
  system?: string[];
  self_names?: string[];
  /** A line that gives the date for the messages under it (KakaoTalk). */
  day_line?: string;
  /** The first line of the file is the chat's title. */
  title_line?: boolean;
  // blocks
  header?: string;
  directions?: Record<string, "sent" | "received">;
  body_after_blank?: boolean;
  first_line_strip?: string;
  separator?: string;
  section_rule?: string;
  preamble?: { match: string }[];
}

export interface ProfileDetail extends FormatProfile {
  derived_from: string;
  spec: ProfileSpec;
  versions: { number: number; note: string; created_at: string; created_by: string; used: boolean; spec_sha256: string }[];
}

export interface PreviewReport {
  whole_file: boolean;
  lines: number;
  nonblank: number;
  unrecognised: number;
  coverage: number;
  unrecognised_lines: { no: number; text: string }[];
  found: number;
  stated: number | null;
  first_local: string | null;
  last_local: string | null;
  backwards: number;
  backwards_seqs: number[];
}

export interface ChatPerson {
  resolved_party?: number | null;
  name: string;
  phone: string;
  message_count: number;
  is_self: boolean;
  in_reading: boolean;
  display_name: string;
  note: string;
  party: { id: number; name: string } | null;
  shown: string;
  /** The sender's account where the export gives one (Teams: email, else Entra ID); "" otherwise. */
  handle: string;
  /** `shown` is a name given to the same account under another name or in another chat of this proceeding. */
  inherited: boolean;
  /** A person of the case with this sender's verified number or account (shown unless you set a name). */
  link: PersonHit | null;
  /** Weaker matches: a name, or an unverified or shared number or account. */
  suggested: PersonHit[];
}

export interface PersonHit {
  party: { id: number; name: string };
  by: "phone" | "account" | "name";
  label: string;
  identifier: string;
  verified: boolean;
}

export interface ChatPeople {
  people: ChatPerson[];
  parties: { id: number; name: string; role: string }[];
}

export type ChangeStatus = "same" | "changed" | "gone" | "new";

interface ChangeSide {
  seq: number;
  sender: string;
  sent_local: string;
  sent_at: string | null;
  kind: MessageKind;
  body: string;
}

export interface ChatChanges {
  old: { generation: number; messages: number; profile: { key: string; version: number | null } | null };
  new: { generation: number; messages: number; profile: { key: string; version: number | null } | null };
  counts: Record<ChangeStatus, number>;
  rows: { status: Exclude<ChangeStatus, "same">; fields: string[]; old: ChangeSide | null; new: ChangeSide | null }[];
  truncated: boolean;
  work: {
    anchor_id: number;
    from_seq: number;
    to_seq: number;
    quote: string;
    notes: number;
    tags: number;
    events: number;
    unchanged: boolean;
    statuses: Exclude<ChangeStatus, "new">[];
    uses: Pick<EvidenceUse, "id" | "anchor_id" | "claim" | "target" | "direction_label">[];
    new_from_seq: number | null;
    new_to_seq: number | null;
  }[];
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
  /** Version of your copy of a format used; null for a built-in format. */
  profile_version: number | null;
}

export interface ParseRow {
  id: number;
  generation: number;
  status: RunStatus;
  error: string;
  finished_at: string | null;
}

export interface Participant {
  id: number;
  name: string;
  phone: string;
  /** Account identity where the export gives one (Teams: email, else Entra ID); "" otherwise. */
  handle: string;
  is_self: boolean;
  message_count: number;
  first_at: string | null;
  last_at: string | null;
}

export interface ChatStats {
  companions?: { queued: number; imported: number; existing: number; failed: number };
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
    stats: ChatStats;
    settings: ParseSettingsUsed | null;
  };
  parses: ParseRow[];
  pending: boolean;
  participants: Participant[];
  /** Messages of this chat that are also in other chats visible in this proceeding (same Teams message id). */
  also_in: { count: number; chats: { label: string; title: string; count: number }[] };
  attachments_linked: number;
  profiles: FormatProfile[];
}

export interface MediaRef {
  name: string;
  present?: boolean | null;
}

export interface ChatMessage {
  /** Out of the case scope (a scope window): shown marked, never found by a search. */
  scope?: { key: string; status: "excluded" | "not_included"; name: string };
  seq: number;
  block_id: number;
  sent_at: string | null;
  sent_local: string | null;
  sent_raw: string;
  precision: Precision;
  tz_status: TzStatus;
  sender: string;
  /** The name to show: your name for this sender (Settings, People), else the sender as written. */
  name: string;
  phone: string;
  direction: Direction;
  kind: MessageKind;
  body: string;
  edited: boolean;
  media: MediaRef[];
  /** What a media placeholder ("<Media omitted>", "null") means, in words. */
  media_note?: { code: string; text: string } | null;
  lines: [number, number];
  bytes: [number, number];
  raw_sha256: string;
  /** The message this one replies to (Teams), by seq in the same reading. */
  reply_to_seq: number | null;
  /** What the language detector on this computer found: one code, several for a mixed message, none when unknown. */
  languages?: string[];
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
  profile_label?: string;
  report?: PreviewReport;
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

/** The checks of one set of rules over the whole file (AI import assistant). */
export interface AssistChecks {
  whole_file: boolean;
  found: number;
  stated: number | null;
  coverage: number;
  unrecognised: number;
  backwards: number;
  first_local: string | null;
  last_local: string | null;
  senders: number;
  date_order: string;
}

/** One request to an AI to propose how a chat is read: what was sent, the proposal, its checks, the outcome. */
export type AssistKind = "format_profile" | "timezone_hint" | "participant_match" | "import_grouping" | "name_proposals";

export interface TimezoneProposal {
  timezone: string;
  confidence: "low" | "medium" | "high";
  reasons: { seq: number; why: string }[];
  other_zones: string[];
}

/** A sender of one chat, as a match lists it. */
export interface MatchSender {
  source: number;
  label: string;
  title: string;
  platform: string;
  name: string;
  phone: string;
  handle: string;
  count: number;
  is_self: boolean;
}

export interface SenderMatch {
  this: MatchSender;
  other: MatchSender;
  basis: "phone" | "account" | "name" | "ai";
  reasons: string[];
  certain: boolean;
}

export interface Activity {
  hours: number[];
  messages: number;
  quiet_from: number | null;
  quiet_share?: number;
  shift: number | null;
}

export interface AssistRun {
  run_id: string;
  kind: AssistKind;
  status: "queued" | "running" | "done" | "failed";
  outcome: "pending" | "accepted" | "rejected" | "invalid";
  ai_profile: string;
  model: string;
  destination: "local_ai" | "hosted_ai";
  base_key: string;
  masked_sample: string;
  input_sha256: string;
  /** A ProfileSpec, a TimezoneProposal, { matches } or { groups }, by kind. */
  proposal: ProfileSpec | TimezoneProposal | { matches: SenderMatch[] } | { groups: GroupCandidate[]; known: number } | null;
  reason: string;
  problems: string[];
  checks: {
    current?: AssistChecks;
    proposal?: AssistChecks;
    current_key?: string;
    activity?: Activity;
    current_tz?: string;
    skipped_chats?: number;
    left_out?: AssistLeft;
    /** import_grouping: how many chats were in the list that was sent. */
    chats?: number;
  };
  accepted_key: string;
  error: string;
  created_at: string;
  finished_at: string | null;
}

// ------------------------------------------------------------------ the same conversation in several chats

/** One chat as a group lists it (services/groups.py chat_row). */
export interface GroupChat {
  source: number;
  label: string;
  title: string;
  platform: Platform;
  platform_label: string;
  message_count: number;
  first: string | null;
  last: string | null;
  file: string;
}

/** What two chats have in common. ``basis`` is "" when it is too little to group them on. */
export interface GroupPair {
  a: string;
  b: string;
  basis: "identical" | "teams_parts" | "overlap" | "";
  identical: boolean;
  thread_id: string;
  shared_ids: number;
  ids: string[];
  shared_text: number;
  /** Comparable text messages in the smaller of the two chats. */
  of: number;
  /** Device-local times of the first and last shared message. */
  first: string;
  last: string;
}

/** Chats that look like one conversation: found by the app, or (basis "ai") suggested by an AI. */
export interface GroupCandidate {
  key: string;
  basis: "identical" | "teams_parts" | "overlap" | "mixed" | "ai";
  chats: GroupChat[];
  pairs: GroupPair[];
  suggested_label: string;
  /** A saved group that already holds some of these chats. */
  extends?: { id: number; label: string } | null;
  suggestion?: boolean;
  reasons?: string[];
}

/** A saved decision: these chats are one conversation (``same``), or are not. */
export interface ChatGroup {
  id: number;
  label: string;
  note: string;
  same: boolean;
  origin: "local" | "ai" | "manual";
  created_at: string;
  chats: GroupChat[];
}

export interface ChatGroups {
  chats: number;
  groups: ChatGroup[];
  separate: ChatGroup[];
  candidates?: GroupCandidate[];
}
