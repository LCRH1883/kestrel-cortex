import { api } from "@caseorg/api-client/api";
import type { Anchor, AnchorSegment } from "./types";

/** Comments people leave on a passage of a source. */
export type CommentCategory = "note" | "question" | "issue" | "followup";

export const COMMENT_CATEGORIES: { value: CommentCategory; label: string; color: string }[] = [
  { value: "note", label: "Note", color: "gold" },
  { value: "question", label: "Question", color: "blue" },
  { value: "issue", label: "Issue / Discrepancy", color: "volcano" },
  { value: "followup", label: "Follow-up", color: "cyan" },
];

export interface SourceComment {
  id: number;
  proceeding: string;
  body: string;
  category: CommentCategory;
  category_label: string;
  resolved: boolean;
  saved_note_id: number | null;
  saved_note_url: string | null;
  created_by: string | null;
  created_at: string;
  updated_at: string;
  anchor_id: number;
  anchor: {
    id: number;
    kind: Anchor["kind"];
    label: string;
    version: number;
    page_start: number | null;
    page_end: number | null;
    locator_label?: string;
    quote: string;
    /** A transcript's lines without the file's line numbers, to show instead of `quote`. */
    words?: string;
    description: string;
    origin: Anchor["origin"];
    segments: AnchorSegment[];
  };
}

export function listSourceComments(code: string, label: string, version: number) {
  return api<SourceComment[]>(
    `proceedings/${code}/evidence/${encodeURIComponent(label)}/versions/${version}/comments`,
  );
}
