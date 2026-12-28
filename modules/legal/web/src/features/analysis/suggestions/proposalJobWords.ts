// Pure helpers for AI view jobs whose finds wait in Inbox → AI suggestions as AI proposals (tested with node --test).

/** The run fields these helpers read (a SuggestionRun from analysis/suggestion-runs). */
export interface ProposalRunLike {
  status: string;
  created_count: number;
  error?: string | null;
  /** partly_read / not_read: how many items were cut short or never reached because of the size limit. */
  scope: { kind: string; id: string | number; partly_read?: number; not_read?: number; partial?: boolean; limited?: boolean; unverified?: number; already_recorded?: boolean; left_out?: unknown; left_out_text?: unknown; some_left_out?: boolean };
}

/** The newest run of this job for this target (runs come newest first). */
export const latestJobRun = <R extends ProposalRunLike>(runs: R[], kind: string, id: string) =>
  runs.find((r) => r.scope.kind === kind && String(r.scope.id) === id);

/** One plain line for the latest run, counting what it found ("deadline" / "deadlines"). */
export function jobRunLine(run: ProposalRunLike, noun: [string, string], busy = "Reading…"): string {
  const n = run.created_count;
  if (run.status === "queued") return "Waiting to start";
  if (run.status === "running") return busy;
  if (run.status === "failed") return `Failed${run.error ? `: ${run.error}` : ""}`;
  const found = n === 0 ? `Finished: no new ${noun[1]} found` : `Finished: ${n} ${n === 1 ? noun[0] : noun[1]} to review`;
  return found + readNote(run.scope);
}

/** What a run left unread because there was too much text, or "" when it read everything. */
export function readNote(scope: ProposalRunLike["scope"]): string {
  const partly = scope.partly_read ?? 0;
  const none = scope.not_read ?? 0;
  const missed = scope.unverified ?? 0;
  const warning = !missed ? "" : scope.kind === "proof_check"
    ? `. Could not verify ${missed} proof ${missed === 1 ? "concern" : "concerns"} against the linked evidence`
    : scope.kind === "order_terms" ? `. ${missed} ${missed === 1 ? "answer" : "answers"} could not be matched with the order's words, so look through the order too`
    : `. Could not verify ${missed} suggested ${missed === 1 ? "date" : "dates"}. Check the original correspondence`;
  const limit = scope.limited ? ". The reply contained more suggestions than this job can review" : "";
  const partial = scope.partial
    ? scope.kind === "draft_edits" ? ". Only the beginning of the draft was read"
      : scope.kind === "deadlines" ? ". Only the first 99 sentences were checked"
      : scope.kind === "order_terms" ? ". Only the first 200 paragraphs were checked"
      : ". Only part of the record was read"
    : "";
  const kept = scope.some_left_out ? ". Not complete: text addressed to an AI was left out" : "";
  const recorded = scope.kind === "deadlines" && scope.already_recorded
    ? ". One or more dates were already in review or on the calendar" : "";
  const notes = partial + limit + recorded + warning + kept;
  if (!partly && !none) return notes ? notes + "." : "";
  const parts = [
    partly ? `${partly} ${partly === 1 ? "item was" : "items were"} only partly read` : "",
    none ? `${none} ${none === 1 ? "item was" : "items were"} not read` : "",
  ].filter(Boolean);
  return `. Too much text: ${parts.join(" and ")}${notes}.`;
}

/** Inbox → AI suggestions, narrowed to one kind of AI proposal. */
export const inboxKindUrl = (code: string, kindLabel: string) =>
  `/c/${encodeURIComponent(code)}/suggestions?${new URLSearchParams({ from: "proposal", kind: kindLabel })}`;


const jobNames: Record<string, string> = {
  deadlines: "Find deadlines", draft_edits: "Suggest draft edits", proof_check: "Check proof", order_terms: "Find in the order",
  claim: "Find links and facts for an allegation", event: "Find links and facts for an event",
  incident: "Find links and facts for an incident", document_facts: "Find facts",
};
const proposalKinds: Record<string, string> = {
  deadlines: "Deadline or court date", draft_edits: "Suggested edits to a draft", proof_check: "Weak proof to look at",
  order_terms: "Something a document requires",
};

export function suggestionActivity(code: string, run: ProposalRunLike & {
  run_id: string; profile: { name: string } | null; created_at: string; finished_at: string | null;
}) {
  const { kind, id } = run.scope;
  const label = proposalKinds[kind];
  const review = label ? inboxKindUrl(code, label) : '/c/' + encodeURIComponent(code) + '/suggestions?from=analysis';
  return {
    key: "job:" + run.run_id, kind: "job" as const, id: run.run_id,
    title: (jobNames[kind] ?? "Find suggestions") + (id === "newest" ? " · newest correspondence" : kind === "order_terms" ? "" : " · " + id),
    who: run.profile?.name ?? "Local AI",
    state: jobRunLine(run, ["suggestion", "suggestions"]),
    running: run.status === "queued" || run.status === "running", failed: run.status === "failed",
    at: run.finished_at ?? run.created_at, canStop: false, canRetry: false,
    href: run.created_count > 0 ? review : undefined,
  };
}
