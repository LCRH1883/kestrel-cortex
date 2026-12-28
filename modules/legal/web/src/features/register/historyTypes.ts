export interface HistoryWhere {
  paragraph?: number;
  version?: number;
  on?: string;
}

export interface HistoryStep {
  kind: string;
  kind_label: string;
  /** False when nobody confirmed a comparison of the two versions: the step was worked out from the wording. */
  checked: boolean;
  from_version_number: number;
  to_version_number: number;
  to_date: string | null;
  from_paragraph_id: number;
  from_locator: string;
  to_paragraph_id: number | null;
  to_locator: string | null;
}

export interface HistoryPlace {
  id: number;
  part: string;
  label: string;
  locator: string;
  text: string;
}

export interface HistoryVersionBrief {
  version_id: number;
  version_number: number;
  title: string;
  date: string | null;
}

export interface HistoryVersion extends HistoryVersionBrief {
  date_kind_label: string | null;
  role_label: string;
  standing: string;
  standing_label: string;
  in_force: { from: string | null; to: string | null } | null;
  paragraph_count: number;
}

export interface HistoryParagraph extends HistoryPlace {
  kind: "paragraph" | "heading";
  level: number;
  order: number;
  printed_text: string;
  corrected_text: string | null;
  source_label: string;
  page: number | null;
  page_end: number | null;
  anchor_id: number | null;
  claims: { id: number; local_id: string; title: string; role: string; role_label: string }[];
  /** Null when there is no other version in force to compare with. */
  state: string | null;
  state_label: string | null;
  checked: boolean;
  now: HistoryPlace[];
  steps: HistoryStep[];
  earlier: HistoryStep[];
}

export interface PleadingHistory {
  family: { id: number; display_label: string; doc_type: string; branch: string; branch_label: string };
  versions: HistoryVersion[];
  on: string | null;
  paragraph_id: number | null;
  shown: (HistoryVersionBrief & {
    standing: string;
    text_version_id: number;
    evidence: { label: string; version: number } | null;
  }) | null;
  operative: HistoryVersionBrief | null;
  compared_with?: HistoryVersionBrief;
  /** Set when the document was withdrawn, struck out or replaced by another document. */
  ended: { kind: string; date: string | null; text: string; replaced_by: { id: number; label: string } | null } | null;
  /** The documents this one took the place of. */
  replaces: { id: number; label: string; date: string | null }[];
  /** Supplements in force together with the version shown. */
  read_with: HistoryVersionBrief[];
  headline: string | null;
  notes: string[];
  paragraphs: HistoryParagraph[];
  added_since: (HistoryPlace & { first_version_number: number; first_date: string | null; steps: HistoryStep[] })[];
  counts: Record<string, number>;
  unchecked: boolean;
}
