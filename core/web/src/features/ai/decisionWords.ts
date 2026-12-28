/**
 * Words and choices for the AI quick-decision panels (Inbox → AI suggestions): a passage's or proposal's state in
 * the Inbox's words, which decisions a decided passage can change to, its review history, and the record an
 * accepted proposal created. Pure, so it can be tested with node --test.
 */

const PASSAGE_STATE: Record<string, string> = {
  candidate: "Suggested",
  approved: "Accepted",
  rejected: "Rejected",
  stale: "Out of date",
};

const PROPOSAL_STATE: Record<string, string> = {
  pending: "Suggested",
  accepted: "Accepted",
  rejected: "Rejected",
  expired: "Out of date",
};

/** "approved" → "Accepted"; an unknown status is shown as it is. */
export const passageStateWords = (status: string) => PASSAGE_STATE[status] ?? status;

/** "pending" → "Suggested"; an unknown status is shown as it is. */
export const proposalStateWords = (status: string) => PROPOSAL_STATE[status] ?? status;

export interface DecisionChoice {
  status: "approved" | "rejected";
  label: "Accept" | "Reject";
}

/**
 * The decisions a passage can change to: the other of Accept / Reject once decided, both when out of date, none
 * while it is still a suggestion (the panel's own Accept and Reject handle that).
 */
export function changeChoices(status: string): DecisionChoice[] {
  const all: DecisionChoice[] = [
    { status: "approved", label: "Accept" },
    { status: "rejected", label: "Reject" },
  ];
  if (status === "candidate") return [];
  return all.filter((c) => c.status !== status);
}

export interface ReviewLike {
  id: number;
  reviewer: string;
  previous_status: string;
  new_status: string;
  note: string;
  created_at: string;
}

export interface HistoryRow {
  id: number;
  who: string;
  at: string;
  /** "Suggested → Accepted", or "Edited (Accepted)" when only the note or topics changed. */
  change: string;
  note: string;
}

/** One line per review, in the order given (newest first from the server). */
export function historyRows(reviews: ReviewLike[] | null | undefined): HistoryRow[] {
  return (reviews ?? []).map((r) => ({
    id: r.id,
    who: r.reviewer || "Someone",
    at: r.created_at,
    change:
      r.previous_status === r.new_status
        ? `Edited (${passageStateWords(r.new_status)})`
        : `${passageStateWords(r.previous_status)} → ${passageStateWords(r.new_status)}`,
    note: (r.note ?? "").trim(),
  }));
}

/** "a, b" against ["a", "b"]: has the note or the topic list changed? */
export function editsChanged(
  before: { explanation: string | null | undefined; tags: string[] | null | undefined },
  after: { explanation: string; tags: string[] },
): boolean {
  if ((before.explanation ?? "").trim() !== after.explanation.trim()) return true;
  const b = before.tags ?? [];
  return b.length !== after.tags.length || b.some((t, i) => t !== after.tags[i]);
}

/** The passage in Inbox → AI suggestions, for "Copy link". */
export const passageLink = (code: string, id: number) =>
  `/c/${encodeURIComponent(code)}/suggestions?show=all&sel=snippet:${id}`;

/** Plain names for the records accepting can create (the server's type names). */
const RECORD_NAMES: Record<string, string> = {
  "drafts.WorkingDocument": "Draft",
  "cases.ClaimIssue": "Claim",
  "cases.Position": "Position on claim",
  "citations.SourceComment": "Comment on a passage",
  "review.ItemTag": "Tag",
  "ai.Snippet": "Passage",
  "arguments.Argument": "Argument",
  "arguments.EvidenceUse": "Evidence use",
  court_date: "Court date",
  "chronology.Event": "Chronology event",
  "binders.BinderEdition": "Binder edition",
  "ai.DocumentTranslation": "Translation of",
  "applications.OrderTerm": "Requirement in",
  "people.CasePersonNote": "Why they matter:",
  task: "Task",
};

/**
 * "chronology_event", "12" → "Chronology event 12"; "cases.ClaimIssue" with summary {local_id: "A4"} → "Claim A4";
 * nothing when no record was created.
 */
export function createdRecordText(
  type: string | null | undefined,
  id: string | number | null | undefined,
  summary?: Record<string, unknown> | null,
): string {
  if (!type) return "";
  const words = type.replace(/[_.]+/g, " ").trim();
  const name = RECORD_NAMES[type] ?? words.charAt(0).toUpperCase() + words.slice(1);
  const ref = summary?.local_id ?? summary?.claim_local_id ?? summary?.label ?? id;
  return ref === null || ref === undefined || ref === "" ? name : `${name} ${ref}`;
}

export interface DraftEdit {
  find: string;
  replace: string;
  reason: string;
}

/**
 * A "Suggested edits to a draft" proposal as the Inbox shows it: which draft, the revision AI read, and each edit.
 * Null when the payload is not one (or was edited into something else).
 */
export function draftEditsView(
  payload: Record<string, unknown> | null | undefined,
): { draft: number; title: string; revision: number | null; edits: DraftEdit[] } | null {
  const draft = Number(payload?.draft);
  const raw = payload?.edits;
  if (!Number.isInteger(draft) || draft <= 0 || !Array.isArray(raw)) return null;
  const edits = raw.filter(
    (e): e is DraftEdit => !!e && typeof e === "object" && typeof e.find === "string" && typeof e.replace === "string",
  );
  if (edits.length !== raw.length) return null;
  const revision = Number(payload?.revision);
  return {
    draft,
    title: typeof payload?.draft_title === "string" && payload.draft_title ? payload.draft_title : `Draft ${draft}`,
    revision: Number.isInteger(revision) && revision > 0 ? revision : null,
    edits: edits.map((e) => ({ find: e.find, replace: e.replace, reason: typeof e.reason === "string" ? e.reason : "" })),
  };
}
