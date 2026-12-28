// Paragraphs of a pleading: numbering, links, answers and suggested matches.

export type SuggestedResponseStance =
  | "admits"
  | "denies"
  | "partly"
  | "no_knowledge"
  | "consents"
  | "opposes"
  | "no_position";

export interface MatchSuggestion {
  kind: "claim_link" | "response_match";
  review_key: string;
  source_version_id: number;
  source_version_number: number;
  source_paragraph_id: number;
  source_paragraph_label: string;
  quoted_passage: string;
  extraction_method: string;
  confidence: "high" | "medium";
  reason: string;
  claim_id?: number;
  claim_local_id?: string;
  claim_summary?: string;
  target_family_id?: number;
  target_family_title?: string;
  target_version_id?: number;
  target_version_number?: number;
  target_passages?: string[];
  target_paragraph_ids?: number[];
  target_paragraph_labels?: string[];
  suggested_stance?: SuggestedResponseStance;
}

export interface SuggestMatchesResponse {
  version_id: number;
  version_number: number;
  extraction_method: string;
  suggestions: MatchSuggestion[];
}

export interface ParagraphClaimLinkRow {
  id: number;
  claim_id: number;
  local_id: string;
  title: string;
  role: string;
  role_label: string;
  note: string;
}

export interface ParagraphResponseRow {
  id: number;
  responding_party_id: number;
  responding_party: string;
  stance: string;
  stance_label: string;
  basis_kind: string;
  basis_kind_label: string;
  rule_reference: string;
  qualification_text: string;
  summary: string;
  responding_paragraph_id: number | null;
  responding_locator: string | null;
  /** What it is worth in the count of answered facts (register/answer_progress.py). "relief" is a position on relief. */
  counts_as: AnswerState | "relief";
}

/** Where a party stands on a paragraph. Only "answered" counts; "by_rule" is a position a rule presumes. */
export type AnswerState = "answered" | "to_check" | "by_rule" | "none";

/** How much of a pleading one party has answered. */
export interface PartyAnswers {
  party_id: number;
  name: string;
  answered: number;
  to_check: number;
  by_rule: number;
  none: number;
  by_stance: Record<string, number>;
}

export interface PleadingAnswers {
  /** "paragraphs" when the pleading has no part that states facts. */
  unit: "facts" | "paragraphs";
  total: number;
  parties: PartyAnswers[];
}

export interface RegisterParagraphRow {
  id: number;
  part: string;
  /** Headings group paragraphs but carry no number. */
  kind: "paragraph" | "heading";
  /** 0 main paragraph, 1 sub-paragraph, 2 sub-sub-paragraph. */
  level: number;
  label: string;
  /** Typed by hand: kept when renumbering, and the paragraphs after it count on from it. */
  label_pinned: boolean;
  /** The label as printed in the document, when it could be read. */
  source_label: string;
  order: number;
  text: string;
  /** What the PDF prints struck out (removed) and underlined (added), as in an amended pleading; null when nothing is. */
  marks?: ParagraphMarks | null;
  /** Kept in the list but not part of the pleading's content (a title page): not searched, counted or compared. */
  left_out?: boolean;
  corrected_text: string;
  /** PDF page the paragraph starts on. */
  page: number | null;
  /** PDF page it ends on, when it runs over a page break. */
  page_end: number | null;
  /** Page corrected by hand; not recalculated. */
  page_manual: boolean;
  /** False when the paragraph's text could not be found in the PDF text, so the page is unchecked. */
  page_verified: boolean;
  anchor_id: number | null;
  claims: ParagraphClaimLinkRow[];
  responses: ParagraphResponseRow[];
  /** One of the paragraphs the count of answers covers: a main paragraph that states a fact. */
  counted: boolean;
  /** Where each party with a recorded answer stands on it, its sub-paragraphs included; empty when not counted. */
  standing: { party_id: number; state: AnswerState; stances: string[] }[];
}

/** Ranges are code-point [start, end) offsets into the paragraph's text. */
export interface ParagraphMarks {
  struck: [number, number][];
  underlined: [number, number][];
  /** The struck-out number printed beside the paragraph's number ("6" beside 7). */
  old_label?: string;
  /** The paragraph's number is printed underlined: it was added or changed. */
  label_added?: boolean;
  /** Set by hand: no longer read from the PDF. */
  manual?: boolean;
}

export type MainNumbering = "1" | "A" | "a" | "I" | "i";

export type SubNumbering = "(a)" | "(i)" | "(1)" | "(A)" | "(I)";

export interface PartNumberingStyle {
  main: MainNumbering;
  sub: SubNumbering;
  subsub: SubNumbering;
  /** False: main numbering continues from the Part before. */
  restart: boolean;
}

export interface VersionParagraphsResponse {
  family_id: number;
  family_label: string;
  version_id: number;
  version_number: number;
  evidence: { label: string; version: number } | null;
  paragraph_styles: Record<string, PartNumberingStyle>;
  /** Null while no answer is recorded. */
  answers: PleadingAnswers | null;
  paragraphs: RegisterParagraphRow[];
}

export interface ParagraphLabelChange {
  id: number;
  old: string;
  new: string;
}

/** Reply to a paragraph edit: the updated list and the labels it renumbered. */
export interface ParagraphEditResponse extends VersionParagraphsResponse {
  changes: ParagraphLabelChange[];
}

/** Reply to a dry run: what would be renumbered, and how many of those paragraphs have links or responses. */
export interface ParagraphEditPreview {
  dry_run: true;
  changes: ParagraphLabelChange[];
  linked: number;
}
