import { readNote } from "./proposalJobWords.ts";
import type { SuggestionRun } from "./types";

type Scope = { kind: SuggestionRun["scope"]["kind"]; id: string | number };

/** The newest AI run that looked at this allegation, incident or event (runs come newest first). */
export const latestRunFor = (runs: SuggestionRun[], scope: Scope) =>
  runs.find((r) => r.scope.kind === scope.kind && String(r.scope.id) === String(scope.id));

/** One plain line for that run in the AI view. */
export function runLine(run: SuggestionRun): string {
  const n = run.created_count;
  if (run.status === "queued") return "Waiting to start";
  if (run.status === "running") return "Looking…";
  if (run.status === "failed") return `Failed${run.error ? `: ${run.error}` : ""}`;
  const result = n === 0 ? "Finished: nothing new found" : `Finished: ${n} ${n === 1 ? "suggestion" : "suggestions"} to review`;
  return result + readNote(run.scope);
}
