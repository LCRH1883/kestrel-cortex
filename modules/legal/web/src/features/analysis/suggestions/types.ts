/**
 * Shared contracts: graph suggestions (review queue), deterministic rules, AI runs and search terms.
 * Endpoints under /api/proceedings/<code>/analysis/. A suggestion is never a record until a user accepts it, and
 * accepting creates the record with its normal defaults: it is not a court finding and grants no permission.
 */

export type SuggestionKind =
  | "event"
  | "date_assertion"
  | "event_relation"
  | "proposition"
  | "claim_event"
  | "incident_link"
  | "inference"
  | "common_origin"
  | "inconsistency"
  | "key_event"
  | "search_term";

export type SuggestionStatus = "proposed" | "accepted" | "rejected" | "needs_sources" | "unresolved";

export interface SuggestionCitation {
  id: number;
  reference: string; // as proposed, e.g. "anchor:52"
  role: "supports" | "challenges" | "describes" | "context";
  resolved: boolean;
  problem: string; // why it did not resolve ("" when resolved)
  // Present only when resolved and visible to this proceeding:
  anchor_id: number | null;
  item_label: string | null; // EV-0042
  version: number | null;
  page_start: number | null;
  page_end: number | null;
  place?: string; // where it is when that is not a page: "TR-0002 45:4–45:5"
  quote: string; // server-resolved passage text
  words?: string; // a transcript's lines without the file's line numbers, to show instead of quote
  reader_href: string | null; // /c/C1/read/EV-0042?v=1&page=5&anchor=52
}

export interface SuggestionSummary {
  id: number;
  local_id: string; // SG1
  kind: SuggestionKind;
  kind_label: string;
  status: SuggestionStatus;
  status_label: string;
  title: string; // short neutral description of what would be created
  citations_ok: boolean;
  problem_count: number;
  origin: "ai" | "rule" | "import";
  origin_label: string; // "AI: local-llama (run r-12)" / "Rule: shared passage"
  created_at: string;
  revision: number;
}

export interface SuggestionReviewRow {
  reviewer: string;
  from_status: SuggestionStatus;
  to_status: SuggestionStatus;
  note: string;
  changes: Record<string, [unknown, unknown]>;
  created_at: string;
}

export interface SuggestionDetail extends SuggestionSummary {
  payload: Record<string, unknown>; // normalised candidate (see suggestions.py for each kind)
  fact?: {
    kind: "reported_event" | "promise" | "deadline";
    stance: "reported" | "denied" | "hypothetical" | "alleged";
    fields: Partial<Record<"actor" | "action" | "recipient" | "amount" | "date" | "deadline" | "condition" | "attribution", string>>;
    message_date?: { sender?: string; written: string; utc: string | null; timezone_status: string | null } | null;
    /** CF7: "matches", or "corrected" with the extractor's own wording in ai_quote. */
    quote_check?: "matches" | "corrected" | "not_found";
    /** The passage was read by the computer from a picture of the page. */
    scan?: boolean;
    ai_quote?: string;
  } | null;
  preview: { label: string; value: string; href?: string }[]; // readable rows of what accepting would create
  rationale: string;
  unresolved_questions: string[];
  /** Set when the source's date has two readings, such as 03/04/2026: the user picks one when accepting. */
  date_choices?: { label: string; date: Record<string, unknown> }[];
  problems: { code: string; message: string }[];
  citations: SuggestionCitation[];
  provenance: {
    origin: string;
    rule: string;
    provider_name: string;
    model_id: string;
    run_id: string;
    destination: string;
    idempotency_key: string;
  };
  /** What the AI run that made it was not given, because the text is addressed to an AI. */
  left_out?: unknown;
  left_out_text?: unknown;
  some_left_out?: boolean;
  edited: boolean;
  /** CF7: why it was rejected ("" when no reason was given). */
  reject_reason?: string;
  accepted: { kind: string; id: number; label: string; href: string } | null;
  reviews: SuggestionReviewRow[];
  editable_fields: string[]; // payload keys the user may edit before accepting (plus "rationale")
  references?: SuggestionReference[]; // reasoning steps only: each conclusion / premise reference, resolved now
}

/**
 * One reference of a reasoning-step suggestion (conclusion or premise) as the server resolves it now. `label` is the
 * record's label, a pending suggestion's "SG3 · … (suggestion, proposed)", or "a record not available here";
 * `problem` is "" when it resolves. Placeholders `prop:SG3` / `inference:SG3` stand for what that suggestion would
 * create and are replaced automatically when it is accepted.
 */
export interface SuggestionReference {
  slot: "conclusion" | "premise";
  group: number | null; // 0-based group position (premises only)
  index: number | null; // 0-based premise position in its group
  kind: string; // prop | element | claim | use | inference
  id: string;
  ref: string; // "prop:P3", "inference:SG12"
  label: string;
  href: string;
  problem: string;
}

/** Inference payload reference, as stored ({kind, id, note?}). */
export interface InferenceRef {
  kind: string;
  id: string;
  note?: string;
}

export interface InferenceGroup {
  label: string;
  kind: string;
  premises: InferenceRef[];
}

export interface SuggestionsResponse {
  results: SuggestionSummary[];
  counts: Partial<Record<SuggestionStatus, number>>;
  truncated: boolean;
}

export type ReviewAction = "accept" | "reject" | "needs_sources" | "unresolved" | "reopen";

export interface ReviewRequest {
  revision: number;
  action: ReviewAction;
  note?: string;
  edits?: Record<string, unknown>; // only with accept; keys from editable_fields
}

export interface RuleRunResult {
  rules: { name: string; label: string; created: number; existing: number }[];
}

export interface SuggestionRun {
  run_id: string;
  status: "queued" | "running" | "done" | "failed";
  profile: { id: number; name: string; destination: string } | null;
  scope: { kind: "claim" | "incident" | "event" | "document_facts" | "order_terms"; id: string | number; left_out?: unknown; left_out_text?: unknown; some_left_out?: boolean };
  has_more?: boolean;
  created_count: number;
  error: string;
  created_at: string;
  finished_at: string | null;
}

export interface SearchTermRow {
  id: number;
  term: string;
  kind: "alias" | "synonym" | "tag";
  target: { kind: string; id: number; label: string; href: string };
  note: string;
  suggestion: string | null; // local id of the suggestion it came from
  created_at: string;
}
