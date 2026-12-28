// Calls and types for step 10: an AI research memo for one allegation (contract10 endpoints).

import { api, ApiError } from "@caseorg/api-client/api";
import type { AiDestination } from "@caseorg/core-web/features/ai/types";

export type MemoRunStatus = "queued" | "running" | "done" | "failed" | "cancelled";
export type MemoLength = "short" | "standard" | "long";

export interface MemoRun {
  id: number;
  claim: { local_id: string; title: string };
  status: MemoRunStatus;
  error: string;
  problems: string[];
  source_counts: { authorities?: number; pinpoints?: number; sections?: number; withheld_quotes?: number } | null;
  document: { id: number; title: string; url: string } | null;
  /** What the AI was not given, because it is addressed to an AI. Shown beside the memo, never in it. */
  left_out?: unknown;
  left_out_text?: unknown;
  some_left_out?: boolean;
  profile: { id: number; name: string; destination: AiDestination } | null;
  created_at: string;
  finished_at: string | null;
}

export interface MemoOptions {
  profile_id?: number;
  model_id?: string;
  reasoning_effort?: string;
  fast_mode?: boolean;
  include_opposing: boolean;
  length: MemoLength;
  instructions: string;
}

const enc = encodeURIComponent;
const base = (code: string) => `proceedings/${enc(code)}`;

export const memoKeys = {
  runs: (code: string, claim: string) => ["research-memo-runs", code, claim] as const,
};

export const memoApi = {
  runs: (code: string, claim: string) =>
    api<{ results: MemoRun[] }>(`${base(code)}/research-memo-runs?claim=${enc(claim)}`).then((r) => r.results),
  /** The run that wrote a draft, if one did. */
  ofDraft: (code: string, draft: number) =>
    api<{ results: MemoRun[] }>(`${base(code)}/research-memo-runs?document=${draft}`).then((r) => r.results[0] ?? null),
  start: (code: string, claim: string, body: MemoOptions) =>
    api<{ run: MemoRun } | MemoRun>(`${base(code)}/claims/${enc(claim)}/research-memo`, {
      method: "POST",
      body: JSON.stringify(body),
    }).then((r) => ("run" in r ? r.run : r)),
  cancel: (code: string, id: number) =>
    api<{ run: MemoRun } | MemoRun>(`${base(code)}/research-memo-runs/${id}/cancel`, { method: "POST" }),
};

export const isActive = (s: MemoRunStatus) => s === "queued" || s === "running";

export const STATUS: Record<MemoRunStatus, { label: string; mark: string }> = {
  queued: { label: "Queued", mark: "m-pending" },
  running: { label: "Drafting", mark: "m-running" },
  done: { label: "Done", mark: "m-ok" },
  failed: { label: "Failed", mark: "m-err" },
  cancelled: { label: "Cancelled", mark: "m-ring" },
};

export const destinationLabel = (d: AiDestination | string | null | undefined) =>
  d === "hosted_ai" ? "Hosted" : d === "local_ai" ? "Local" : "Unknown destination";

/** Plain words for a failed start or cancel. */
export function memoErrorText(e: unknown, localId: string): string {
  if (e instanceof ApiError) {
    if (e.status === 404 || e.status === 501 || e.status === 405)
      return "The research memo service is not available on this server yet.";
    if (e.status === 409)
      return `A memo for ${localId} is already queued or being drafted. Wait for it to finish, or cancel it below.`;
    if (e.status === 403) return "You do not have permission to draft memos in this proceeding.";
    if (e.status >= 500) return `The server could not start the memo (${e.status}). Try again; if it keeps failing, check the server log.`;
    return e.message;
  }
  return e instanceof Error ? e.message : "Something went wrong.";
}
