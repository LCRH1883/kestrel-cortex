// Mirrors the timeline, density, search, views and clock endpoints of core/caseorg_core/chats.
import type { Direction, MediaRef, MessageKind, Platform, SourceStatus, TzStatus } from "../types";

export type Grouping = "minute" | "strict" | "hour" | "day";

/** One chat in the side-by-side view. `col` is its position (0-based) in `sources`. */
export interface TimelineColumn {
  col: number;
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
}

export interface TimelineMessage {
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
  direction: Direction;
  kind: MessageKind;
  body: string;
  edited: boolean;
  media: MediaRef[];
  lines: [number, number];
}

export interface TimelinePage {
  columns: TimelineColumn[];
  messages: TimelineMessage[];
  before_cursor: string | null;
  after_cursor: string | null;
  has_before: boolean;
  has_after: boolean;
  anchor: string | null;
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
  body: string;
}

export interface SearchResult {
  hits: SearchHit[];
  total: number;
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
  created_at: string;
  updated_at: string;
}

export type TimelineViewInput = Pick<TimelineView, "title" | "columns" | "grouping" | "gap_minutes" | "display_tz">;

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
