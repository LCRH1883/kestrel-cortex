import { api } from "@caseorg/api-client/api";

/** One of our pleading drafts: its register entry, the Word working document, and what is still missing. */
export interface PleadingDraft {
  id: number;
  form: "nocc" | "response";
  form_label: string;
  /** e.g. "Notice of Civil Claim" or "Response to Civil Claim". */
  title: string;
  family_id: number;
  family_label: string;
  /** The register's status for the current version, e.g. "Draft" or "Current". */
  register_status: string;
  document_id: number;
  revision: number | null;
  updated_at: string;
  filed: { version_id: number; filed_on: string; file_number: string; has_copy: boolean } | null;
  /** For a response: the pleading served on us that it answers. */
  answers: { family_id: number; label: string } | null;
  /** For a response: the parties it is made for. */
  parties: { id: number; name: string }[];
  /** What the case's records still lack for this form (empty once filed). */
  gaps: string[];
  /** The same lines with where in the case to fix each: a path under /c/<code>/, "answers" for the answers to
   * the served pleading, or "" when there is nowhere to go. */
  missing: { text: string; to: string }[];
  /** Parties still marked Proposed, which the filing can name (our notice of civil claim only). */
  proposed_parties: { id: number; name: string; role_label: string }[];
}

export interface FilingBody {
  court_file_number: string;
  filed_on: string;
  registry?: string;
  evidence_label?: string;
  named_party_ids?: number[];
}

/** A registered pleading (not one of our drafts), with what can be done next. */
export interface PleadingRow {
  id: number;
  label: string;
  type: string;
  type_code: string;
  filed_by: "" | "us" | "other";
  party: { id: number; name: string; side: string } | null;
  date: string | null;
  date_kind: string;
  has_file: boolean;
  paragraphs: number;
  can_answer: boolean;
  responses: { draft_id: number; filed: boolean }[];
}

export type CourtField = "court" | "registry" | "court_file_number";

export interface Suggestions {
  family_id: number;
  version_id: number | null;
  filed_by: "" | "us" | "other";
  filer_role: string;
  message: string;
  court: { field: CourtField; value: string; current: string; state: "same" | "empty" | "differs" }[];
  parties: {
    name: string;
    kind: "person" | "organization";
    role: string;
    role_label: string;
    side: "ours" | "opposing" | "neutral";
    state: "in_case" | "other_role" | "known" | "new";
    proceeding_party_id: number | null;
    /** The person or organization, when already recorded (in this case or another). */
    party_id: number | null;
    similar: { party_id: number; name: string; exact: boolean }[];
  }[];
  filer: { proceeding_party_id: number; name: string } | null;
  service: {
    label: string;
    text: string;
    address: { line1: string; line2: string; city: string; region: string; postal_code: string; country: string };
    email: string;
    party: { proceeding_party_id: number; party_id: number; name: string } | null;
    recorded: boolean;
    email_recorded: boolean;
  }[];
  /** The lawyer who signed the pleading, with the firm from the address for service. */
  lawyers: {
    name: string;
    firm: string;
    party_id: number | null;
    firm_id: number | null;
    /** The filing party, or every party in the filer's role. */
    acts_for: { id: number; name: string }[];
    side: "ours" | "opposing" | "neutral" | "unknown";
    role_id: number | null;
    /** Whom the recorded lawyer acts for now. */
    acting: number[];
    similar: { party_id: number; name: string }[];
    state: "new" | "partly" | "in_case";
  }[];
  paragraphs: { stored: number };
}

export type FactStance = "admits" | "denies" | "no_knowledge";
export type ReliefStance = "consents" | "opposes" | "no_position";

export interface Answers {
  draft_id: number;
  filed: boolean;
  parties: { id: number; name: string; role_label: string }[];
  paragraphs: {
    id: number;
    part: string;
    kind: "facts" | "relief" | "legal" | "other";
    label: string;
    text: string;
    claims: string[];
    stance: FactStance | "" | "mixed";
    relief_recorded: boolean;
  }[];
  relief: { id: number; local_id: string; wording: string; paragraph: string; stance: ReliefStance | "" | "mixed" }[];
  counts: { facts: number; facts_answered: number; relief: number; relief_answered: number };
}

const enc = encodeURIComponent;
const base = (code: string) => `proceedings/${enc(code)}/pleading-drafts`;
const json = (method: string, body: unknown) => ({ method, body: JSON.stringify(body) });

export const intakeApi = {
  list: (code: string) => api<PleadingDraft[]>(base(code)),
  start: (code: string) => api<PleadingDraft>(base(code), { method: "POST" }),
  startResponse: (code: string, answersFamilyId: number, partyIds: number[]) =>
    api<PleadingDraft>(base(code), json("POST", { form: "response", answers_family_id: answersFamilyId, party_ids: partyIds })),
  rebuild: (code: string, id: number) => api<PleadingDraft>(`${base(code)}/${id}/rebuild`, { method: "POST" }),
  file: (code: string, id: number, body: FilingBody) => api<PleadingDraft>(`${base(code)}/${id}/file`, json("POST", body)),
  answers: (code: string, id: number) => api<Answers>(`${base(code)}/${id}/answers`),
  answerParagraphs: (code: string, id: number, paragraphIds: number[], stance: FactStance | "") =>
    api<Answers>(`${base(code)}/${id}/answers/paragraphs`, json("PUT", { paragraph_ids: paragraphIds, stance })),
  answerRelief: (code: string, id: number, reliefId: number, stance: ReliefStance | "") =>
    api<Answers>(`${base(code)}/${id}/answers/relief`, json("PUT", { relief_id: reliefId, stance })),
  reliefFromParagraphs: (code: string, id: number, paragraphIds: number[]) =>
    api<Answers>(`${base(code)}/${id}/answers/relief-from-paragraphs`, json("POST", { paragraph_ids: paragraphIds })),
  pleadings: (code: string) => api<PleadingRow[]>(`proceedings/${enc(code)}/pleadings`),
  suggestions: (code: string, familyId: number) =>
    api<Suggestions>(`proceedings/${enc(code)}/pleadings/${familyId}/suggestions`),
  setFiler: (code: string, familyId: number, partyId: number) =>
    api<unknown>(`proceedings/${enc(code)}/documents/${familyId}`, json("PATCH", { party_id: partyId })),
};

export const draftsKey = (code: string) => ["pleading-drafts", code] as const;
export const pleadingsKey = (code: string) => ["pleadings", code] as const;
export const answersKey = (code: string, id: number) => ["pleading-answers", code, id] as const;

export const FACT_STANCES: { value: FactStance; label: string }[] = [
  { value: "admits", label: "Admitted" },
  { value: "denies", label: "Denied" },
  { value: "no_knowledge", label: "Outside knowledge" },
];
export const RELIEF_STANCES: { value: ReliefStance; label: string }[] = [
  { value: "consents", label: "Consents" },
  { value: "opposes", label: "Opposes" },
  { value: "no_position", label: "No position" },
];
