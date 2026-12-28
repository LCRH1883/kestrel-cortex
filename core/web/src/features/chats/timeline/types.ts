import type { RowFold } from "./rows";
// Mirrors the timeline, density, search, views and clock endpoints of core/caseorg_core/chats.
import type { TranslationWords } from "./layerChoice";
import type { TimelineTranscript } from "./voiceNotes";
import type { Direction, MediaRef, MessageKind, Platform, SourceStatus, TzStatus } from "../types";

export type Grouping = "minute" | "strict" | "hour" | "day";

/** A translation layer of a column's chat, as the timeline names it. */
export interface ColumnLayer {
  id: number;
  target_language: string;
  method: string;
  /** In words: "Local AI", "Typed by hand", "Imported file". */
  method_label: string;
  /** The name of the file an imported layer came from, else null. */
  imported_from: string | null;
}

/** The chosen layer's translation of one message. The original stays in `body`. */
export interface MessageTranslation extends TranslationWords {
  id: number;
  layer: number;
  target_language: string;
  note: string;
}

/** One chat in the side-by-side view. `col` is its position (0-based) in `sources`. */
export interface TimelineColumn {
  col: number;
  /** Private imports: the import's id. */
  review?: number;
  label: string;
  version: number;
  title: string;
  platform: Platform;
  platform_label: string;
  status: SourceStatus;
  generation: number | null;
  timezone: string;
  timezone_confirmed: boolean;
  offset_seconds: number;
  /** First and last timed message, clock offset applied. Null when the chat has no timed message. */
  coverage_start: string | null;
  coverage_end: string | null;
  message_count: number;
  untimed_count: number;
  /** Null when the chat has no parse yet. */
  precision: "minute" | "second" | "mixed" | null;
  flags: { code: string; label: string }[] | Record<string, unknown>;
  /** The layer shown under this column's messages (timeline pages only); null when none is chosen or found. */
  translation?: ColumnLayer | null;
  /** The layers of this chat that can be chosen (timeline pages only). */
  translation_layers?: ColumnLayer[];
  /** Private imports: senders and owner, keyed as in the import's People & colours. */
  senders?: { key: string; party: number | null }[];
  owner?: string | null;
}

/** A private import's Confidential / Ignored section: folded into one bar until opened. */
export interface MessageSection {
  id: number;
  status: "confidential" | "ignore";
  label: string;
  /** Messages folded into this bar (one stretch of the section). */
  count: number;
  /** Messages in the whole section; more than ``count`` when its stretches are apart. */
  total: number;
  open: boolean;
}

export interface TimelineMessage {
  /** Key of the opened out-of-scope stretch (case scope) this message is in. */
  fold?: string;
  /** Private imports: the section this message is in (or, for kind "section", the section it folds). */
  section?: MessageSection;
  /** Private imports: the sender, as keyed in the import's People & colours. */
  sender_key?: string;
  /** "<col>:<seq>" */
  id: string;
  col: number;
  seq: number;
  /** Effective instant (UTC, the column's clock offset applied). */
  at: string;
  /** Instant as read from the export (UTC, no offset). */
  sent_at: string;
  sent_local: string | null;
  sent_raw: string;
  precision: "minute" | "second";
  tz_status: TzStatus;
  sender: string;
  /** Your name for the sender (chat Settings, Names), else the sender as written. */
  name: string;
  direction: Direction;
  kind: MessageKind;
  body: string;
  edited: boolean;
  media: MediaRef[];
  lines: [number, number];
  /** The same message (same Teams message id) in an earlier column of this view; null when this is the first. */
  conflict?: boolean;
  duplicate_of: DuplicateOf | null;
  /** The translation of this message in its column's chosen layer, shown under the original; null when none. */
  translation?: MessageTranslation | null;
  /**
   * For a message that sent a voice note, in a column that shows a translation: the checked transcript of each file,
   * with that layer's translation of it. Never part of `body`; empty when the column shows no translation.
   */
  transcripts?: TimelineTranscript[];
}

export interface DuplicateOf {
  col: number;
  seq: number;
}

export interface TimelinePage {
  columns: TimelineColumn[];
  messages: TimelineMessage[];
  before_cursor: string | null;
  after_cursor: string | null;
  has_before: boolean;
  has_after: boolean;
  anchor: string | null;
  /** Out-of-scope stretches of the case scope that hold messages of these chats. */
  folds?: RowFold[];
}

export interface DensityResponse {
  tz: string;
  bucket: "day" | "hour";
  columns: TimelineColumn[];
  /** Only non-empty buckets, ascending. `start` is "2024-10-13" (day) or "2024-10-13T09:00" (hour). */
  buckets: { start: string; counts: number[] }[];
}

export interface SearchHit {
  id: string;
  col: number;
  seq: number;
  at: string;
  sender: string;
  /** Your name for the sender (chat Settings, Names), else the sender as written. */
  name: string;
  body: string;
  conflict?: boolean;
  duplicate_of: DuplicateOf | null;
}

/** A voice note whose transcript contains the words: a hit of its own kind, never a message's text. */
export interface TranscriptSearchHit {
  /** "<col>:<seq>" of the message that sent the voice note. */
  id: string;
  col: number;
  seq: number;
  at: string;
  transcript: number;
  /** The voice note's file name. */
  name: string;
  snippet: string;
  status_label: string;
}

export interface SearchResult {
  hits: SearchHit[];
  total: number;
  transcript_hits?: TranscriptSearchHit[];
}

export interface TimelineView {
  id: number;
  title: string;
  /** Labels still visible, in column order. */
  columns: string[];
  /** Saved labels that are no longer visible here. */
  hidden_columns: number;
  grouping: Grouping;
  gap_minutes: number;
  /** IANA zone; "" = the viewer's browser zone. */
  display_tz: string;
  /** Chat label → id of the translation layer shown under its messages (only chats still shown, layers in use). */
  translations: Record<string, number>;
  created_at: string;
  updated_at: string;
}

export type TimelineViewInput = Pick<
  TimelineView,
  "title" | "columns" | "grouping" | "gap_minutes" | "display_tz" | "translations"
>;

export interface ClockCorrection {
  offset_seconds: number;
  previous_offset_seconds: number;
  reason: string;
  created_by: string | null;
  created_at: string;
}

export interface ClockState {
  offset_seconds: number;
  history: ClockCorrection[];
}

/** Where the loaded window starts: a time, a message ("<col>:<seq>"), or the start of the chats. */
export type Origin = { at: string } | { msg: string } | null;
