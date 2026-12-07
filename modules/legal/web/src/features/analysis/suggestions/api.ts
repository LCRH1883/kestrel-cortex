// Calls for the suggestions review queue: suggestions, review actions, rules, AI runs and search terms.
// Endpoints: server/analysis/api_suggestions.py, api_search_terms.py, api_suggestion_runs.py. Shapes: ./types.ts.

import { api, ApiError, csrfHeader } from "@caseorg/api-client/api";
import type {
  ReviewRequest,
  RuleRunResult,
  SearchTermRow,
  SuggestionDetail,
  SuggestionKind,
  SuggestionRun,
  SuggestionsResponse,
  SuggestionStatus,
} from "./types";

const P = (code: string) => `proceedings/${encodeURIComponent(code)}/analysis`;
const json = (method: string, body: unknown): RequestInit => ({ method, body: JSON.stringify(body) });
const enc = encodeURIComponent;

/** DELETE that tolerates an empty 204 and keeps the server's reason on refusal. */
async function del(path: string): Promise<void> {
  const res = await fetch(`/api/${path}`, {
    method: "DELETE",
    credentials: "same-origin",
    headers: { "X-CSRFToken": csrfHeader(), Accept: "application/json" },
  });
  if (!res.ok) {
    let detail = res.statusText;
    let data: Record<string, unknown> | undefined;
    try {
      data = await res.json();
      detail = (data?.detail as string) ?? detail;
    } catch {
      /* no body */
    }
    throw new ApiError(res.status, detail, data);
  }
}

export type StatusFilter = SuggestionStatus | "all";
export type RunScopeKind = "claim" | "incident" | "event";
export type TermKind = SearchTermRow["kind"];

export const sgKeys = {
  all: (code: string) => ["analysis-suggestions", code] as const,
  list: (code: string, q: string) => ["analysis-suggestions", code, "list", q] as const,
  detail: (code: string, localId: string) => ["analysis-suggestions", code, "detail", localId] as const,
  runs: (code: string) => ["analysis-suggestions", code, "runs"] as const,
  terms: (code: string) => ["analysis-search-terms", code] as const,
  pickers: (code: string, what: string) => ["analysis-suggestions", code, "picker", what] as const,
};

export function listQuery(f: { status?: StatusFilter; kind?: string; origin?: string }) {
  const q = new URLSearchParams();
  // The server defaults to status=proposed; "all" is sent explicitly.
  if (f.status && f.status !== "proposed") q.set("status", f.status);
  if (f.kind) q.set("kind", f.kind);
  if (f.origin) q.set("origin", f.origin);
  return q.toString();
}

export const sgApi = {
  list: (code: string, q: string) => api<SuggestionsResponse>(`${P(code)}/suggestions${q ? `?${q}` : ""}`),
  detail: (code: string, localId: string) => api<SuggestionDetail>(`${P(code)}/suggestions/${enc(localId)}`),
  patch: (
    code: string,
    localId: string,
    body: {
      revision: number;
      rationale?: string;
      payload?: Record<string, unknown>;
      citations?: { ref: string; role: string }[];
      unresolved_questions?: string[];
    },
  ) =>
    api<SuggestionDetail>(`${P(code)}/suggestions/${enc(localId)}`, json("PATCH", body)),
  review: (code: string, localId: string, body: ReviewRequest) =>
    api<SuggestionDetail>(`${P(code)}/suggestions/${enc(localId)}/review`, json("POST", body)),
  runRules: (code: string) => api<RuleRunResult>(`${P(code)}/suggestions/rules`, json("POST", {})),

  runs: async (code: string) => rows<SuggestionRun>(await api<unknown>(`${P(code)}/suggestion-runs`)),
  startRun: (code: string, body: { profile_id?: number; scope: { kind: RunScopeKind; id: string | number }; instructions?: string }) =>
    api<SuggestionRun>(`${P(code)}/suggestion-runs`, json("POST", body)),

  terms: async (code: string) => rows<SearchTermRow>(await api<unknown>(`${P(code)}/search-terms`)),
  addTerm: (code: string, body: { term: string; kind: TermKind; target: string; note?: string }) =>
    api<SearchTermRow>(`${P(code)}/search-terms`, json("POST", body)),
  deleteTerm: (code: string, id: number) => del(`${P(code)}/search-terms/${id}`),
};

/** Lists come back as a bare array or as `{results}`. */
function rows<T>(data: unknown): T[] {
  if (Array.isArray(data)) return data as T[];
  const r = (data as { results?: T[] } | null)?.results;
  return Array.isArray(r) ? r : [];
}

// ---------------------------------------------------------------- pickers (existing endpoints)

export interface PickOption {
  value: string; // opaque reference, e.g. "event:12", "incident:INC-1", "prop:P3", or a claim local id
  label: string;
}

export const pickerApi = {
  claims: async (code: string): Promise<PickOption[]> =>
    rows<{ local_id: string; title: string }>(await api<unknown>(`proceedings/${code}/claims`)).map((c) => ({
      value: c.local_id,
      label: `${c.local_id} · ${c.title}`,
    })),
  incidents: async (code: string): Promise<PickOption[]> =>
    rows<{ local_id: string; label: string }>(await api<unknown>(`${P(code)}/incidents`)).map((i) => ({
      value: i.local_id,
      label: `${i.local_id} · ${i.label}`,
    })),
  events: async (code: string): Promise<PickOption[]> => {
    const t = await api<{ events: { id: number; description: string; date_label: string }[] }>(`proceedings/${code}/chronology`);
    return t.events.map((e) => ({ value: String(e.id), label: `${e.date_label || "Undated"} · ${e.description}` }));
  },
  propositions: async (code: string): Promise<PickOption[]> =>
    rows<{ local_id: string; text: string }>(await api<unknown>(`${P(code)}/propositions`)).map((p) => ({
      value: p.local_id,
      label: `${p.local_id} · ${p.text}`,
    })),
  /** Visible reasoning steps; value is the local id (I3). */
  inferences: async (code: string): Promise<PickOption[]> =>
    rows<{ local_id: string; reasoning: string }>(await api<unknown>(`${P(code)}/inferences`)).map((s) => ({
      value: s.local_id,
      label: `${s.local_id} · ${s.reasoning}`,
    })),
  /** This proceeding's visible evidence uses; value is the numeric id. */
  uses: async (code: string): Promise<PickOption[]> =>
    rows<{ id: number; label: string; page_start: number | null; direction_label: string; target: string }>(
      await api<unknown>(`proceedings/${enc(code)}/evidence-uses`),
    ).map((u) => ({
      value: String(u.id),
      label: `Use ${u.id} · ${u.label}${u.page_start ? ` p. ${u.page_start}` : ""} · ${u.direction_label.toLowerCase()} ${u.target}`,
    })),
  /** The legal elements of one allegation; value is the numeric id. */
  elements: async (code: string, claim: string): Promise<PickOption[]> =>
    rows<{ id: number; claim: string; label: string }>(
      await api<unknown>(`proceedings/${enc(code)}/claims/${enc(claim)}/elements`),
    ).map((e) => ({ value: String(e.id), label: `${e.claim} · ${e.label}` })),
  /** Open (not accepted or rejected) suggestions of one kind; value is the SG id. */
  openSuggestions: async (code: string, kind: SuggestionKind): Promise<PickOption[]> =>
    (await sgApi.list(code, listQuery({ status: "all", kind }))).results
      .filter((s) => s.status !== "accepted" && s.status !== "rejected")
      .map((s) => ({ value: s.local_id, label: `${s.local_id} · ${s.title} (suggestion, ${s.status_label.toLowerCase()})` })),
};

// ---------------------------------------------------------------- labels

export const STATUS_OPTIONS: { value: SuggestionStatus; label: string; hint: string }[] = [
  { value: "proposed", label: "Proposed", hint: "Candidates waiting for review" },
  { value: "needs_sources", label: "Needs more sources", hint: "Sent back: more sources are needed before deciding" },
  { value: "unresolved", label: "Left unresolved", hint: "Kept aside without a decision" },
  { value: "accepted", label: "Accepted", hint: "Added to the private working analysis" },
  { value: "rejected", label: "Rejected", hint: "Not added; kept with the reviewer's note" },
];

export const KIND_LABELS: Record<SuggestionKind, string> = {
  event: "Event",
  date_assertion: "Date wording",
  event_relation: "Event relation",
  proposition: "Proposition",
  incident_link: "Incident member",
  inference: "Reasoning step",
  common_origin: "Possible common origin",
  inconsistency: "Statements to compare",
  key_event: "Key event",
  search_term: "Search term",
};

export const ORIGIN_OPTIONS: { value: "ai" | "rule" | "import"; label: string }[] = [
  { value: "ai", label: "AI" },
  { value: "rule", label: "Rule" },
  { value: "import", label: "Added by hand or imported" },
];

/** Choices for payload fields that take a fixed set of values (others are edited as text). */
export const FIELD_CHOICES: Record<string, { value: string; label: string }[]> = {
  relation_type: [
    { value: "precedes", label: "Precedes" },
    { value: "causes", label: "Caused" },
    { value: "contributed_to", label: "Contributed to" },
    { value: "resulted_in", label: "Resulted in" },
    { value: "depends_on", label: "Depends on" },
    { value: "alternative_explanation", label: "Alternative explanation of" },
  ],
  dispute_state: [
    { value: "unknown", label: "Not yet known" },
    { value: "undisputed", label: "Not disputed" },
    { value: "disputed", label: "Disputed" },
  ],
};

export const TERM_KINDS: { value: TermKind; label: string }[] = [
  { value: "alias", label: "Alias" },
  { value: "synonym", label: "Synonym" },
  { value: "tag", label: "Tag" },
];

export const RUN_STATUS_LABEL: Record<SuggestionRun["status"], string> = {
  queued: "Queued",
  running: "Running",
  done: "Finished",
  failed: "Failed",
};

export const destinationWords = (d: string | null | undefined) =>
  d === "hosted_ai" ? "hosted (a provider outside this computer)" : d === "local_ai" ? "local (on this computer or network)" : d || "—";

export function errorText(e: unknown, what: string): string {
  if (e instanceof ApiError) {
    if (e.status === 501) return `The ${what} service is not available yet.`;
    if (e.status === 409 && e.data?.code === "stale_revision") return "This changed elsewhere. The latest version is shown; try again.";
    const problems = e.data?.problems;
    if (Array.isArray(problems) && problems.length) {
      return `${e.message} ${problems.map((p) => (p as { message?: string }).message ?? String(p)).join(" ")}`.trim();
    }
    return e.message;
  }
  return e instanceof Error ? e.message : `Could not load the ${what}.`;
}

export function citationsText(s: { citations_ok: boolean; problem_count: number }) {
  if (s.citations_ok && s.problem_count === 0) return "All citations resolved";
  const n = s.problem_count || 1;
  // Citations fine but the payload refers to something unresolved (e.g. an imported Argdown step naming a new
  // statement): say so, rather than calling it a citation problem.
  if (s.citations_ok) return `${n} unresolved ${n === 1 ? "reference" : "references"}`;
  return `${n} citation ${n === 1 ? "problem" : "problems"}`;
}
