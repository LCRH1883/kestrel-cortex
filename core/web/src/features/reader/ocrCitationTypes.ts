// Citation review after a document's text was read again (server/citations/review_items.py).

import type { Rect } from "@caseorg/viewers/pdf/types";

/** One of page (paged sources) or block (sections) is set; offsets are code points unless `units` says otherwise. */
export interface ReviewSegment {
  page?: number | null;
  block?: string | null;
  start: number;
  end: number;
}

export interface PageMark {
  page: number;
  rects: Rect[];
}

/** A place in the current text the passage may be. `near`: similar words, not the same ones. */
export interface ReviewCandidate {
  segments: ReviewSegment[];
  text: string;
  marks: PageMark[];
  near: boolean;
}

export type ReviewStatus =
  | "exact_match" | "several_matches" | "found_elsewhere" | "text_changed" | "region_or_non_text";

export interface ReviewDecision {
  action: "keep_original" | "reanchor";
  new_anchor_id: number | null;
  /** The app followed the same words on its own. */
  automatic?: boolean;
  actor: string | null;
  at: string;
}

export interface ReviewCitation {
  anchor_id: number;
  kind: string;
  status: ReviewStatus;
  old_version: number;
  old_quote: string;
  old_run: { generation: number } | null;
  old_marks: PageMark[];
  page_start: number | null;
  page_end: number | null;
  suggested_segments: ReviewSegment[] | null;
  candidates: ReviewCandidate[];
  /** An area of a page: the same page exists in the current reading. */
  same_area: boolean;
  new_page_text_excerpt: string;
  usage_counts: Record<string, number>;
  immutable_usage_counts: Record<string, number>;
  reviewed?: boolean;
  review_decision?: ReviewDecision | null;
}

export interface ReviewCitationList {
  version: { id: number; label: string; number: number; kind: string };
  current_run: { id: number; generation: number } | null;
  pending_count: number;
  total_count?: number;
  items: ReviewCitation[];
}

export type ReviewChoice =
  | { action: "keep_original" }
  | { action: "reanchor"; segments?: ReviewSegment[]; units?: "utf16" };
