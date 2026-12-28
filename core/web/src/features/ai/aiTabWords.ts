/**
 * Plain words for the AI tab (AiTab.tsx) and AI activity in the sidebar (AiActivity.tsx): what a question's or
 * agent run's state means, where the question goes, the link to the passage an answer quotes, and which jobs the
 * top bar lists. Pure, so it can be tested without a browser.
 */
import type { AgentRunStatus, AiCitation, AiDestination, AiQuestionStatus } from "./types";

export const QUESTION_WORDS: Record<AiQuestionStatus, string> = {
  queued: "Waiting to start",
  running: "Finding passages and writing an answer…",
  ok: "Answered",
  no_results: "No passage in this case matches",
  provider_error: "The AI service could not answer",
  auth_error: "The AI service did not accept the sign-in",
  cancelled: "Stopped",
};

export const inFlight = (s: AiQuestionStatus | undefined) => s === "queued" || s === "running";

/** Where a question goes, in words; every job shows this before it is sent. */
export function privacyNote(p: { name: string; destination: AiDestination } | null | undefined): string {
  if (!p) return "";
  return p.destination === "local_ai"
    ? `Local AI (${p.name}): stays on this computer`
    : `Sent to ${p.name}: privileged and restricted items are left out`;
}

/** The reader at the quoted page (and anchor), so every answer leads back to its source. */
export function citationHref(code: string, c: AiCitation): string {
  const q = new URLSearchParams({ v: String(c.version) });
  if (c.page) q.set("page", String(c.page));
  if (c.anchor_id) {
    q.set("anchor", String(c.anchor_id));
    // CF7: opened from an answer, the reader offers "New event from this passage".
    q.set("ai", "1");
  }
  return `/c/${encodeURIComponent(code)}/read/${encodeURIComponent(c.label)}?${q}`;
}

export const citationLabel = (c: AiCitation) => `${c.label} v${c.version}${c.page ? ` p. ${c.page}` : ""}`;

/** Name a selection of items: "EV-0003", "EV-0003 and EV-0007", "EV-0003 and 4 more". */
export function scopeWords(labels: string[]): string {
  if (labels.length <= 1) return labels[0] ? `About ${labels[0]}` : "About the whole case";
  if (labels.length === 2) return `About ${labels[0]} and ${labels[1]}`;
  return `About ${labels[0]} and ${labels.length - 1} more`;
}

/** The short name a screen gives its selection in the AI view's "About" switch. */
export const selectionTitle = (labels: string[], noun = "item", plural = `${noun}s`) =>
  labels.length === 1 ? labels[0] : `${labels.length} selected ${labels.length === 1 ? noun : plural}`;

/** The question the Summarise button asks about the selection; the answer quotes and links like any other. */
export const summariseQuestion = () =>
  `Summarise the selected material. Cover what it is, who is involved, the key dates, and anything anyone asks for, agrees to or ` +
  "promises. Keep it short and quote the passages you rely on.";

export const RUN_WORDS: Record<AgentRunStatus, string> = {
  queued: "Waiting to start",
  running: "Working…",
  completed: "Done",
  failed: "Failed",
  cancelled: "Stopped",
  refused: "Not allowed to run here",
};

/** How long a finished job stays in the top bar. */
export const RECENT_MS = 10 * 60_000;

export interface ActivityRow {
  key: string;
  kind: "question" | "run" | "job";
  href?: string;
  id: number | string;
  title: string;
  /** Who does the work: the AI service or agent. */
  who: string;
  state: string;
  running: boolean;
  failed: boolean;
  at: string;
  canStop: boolean;
  canRetry: boolean;
}

interface QuestionLike {
  id: number;
  question: string;
  status: AiQuestionStatus;
  profile_name: string | null;
  created_at: string;
  finished_at: string | null;
}
interface RunLike {
  run_id: string;
  prompt: string;
  status: AgentRunStatus;
  agent_id: string;
  created_at: string;
  finished_at: string | null;
}

const QUESTION_FAILED: AiQuestionStatus[] = ["provider_error", "auth_error"];
const RUN_FAILED: AgentRunStatus[] = ["failed", "refused"];

/**
 * The jobs AI activity lists: everything running, then whatever finished in the last RECENT_MS, newest first.
 * A question can be stopped only while it waits to start; a failed or stopped question can be asked again.
 */
export function activityRows(
  questions: QuestionLike[], runs: RunLike[], now: number, recentMs = RECENT_MS, jobs: ActivityRow[] = [],
): ActivityRow[] {
  const recent = (finished: string | null) => !!finished && now - Date.parse(finished) <= recentMs;
  const rows: ActivityRow[] = [
    ...jobs.filter((job) => job.running || recent(job.at)),
    ...questions
      .filter((q) => inFlight(q.status) || recent(q.finished_at))
      .map((q) => ({
        key: `question:${q.id}`,
        kind: "question" as const,
        id: q.id,
        title: q.question,
        who: q.profile_name ?? "AI",
        state: QUESTION_WORDS[q.status] ?? q.status,
        running: inFlight(q.status),
        failed: QUESTION_FAILED.includes(q.status),
        at: q.finished_at ?? q.created_at,
        canStop: q.status === "queued",
        canRetry: QUESTION_FAILED.includes(q.status) || q.status === "cancelled",
      })),
    ...runs
      .filter((r) => r.status === "queued" || r.status === "running" || recent(r.finished_at))
      .map((r) => ({
        key: `run:${r.run_id}`,
        kind: "run" as const,
        id: r.run_id,
        title: r.prompt,
        who: r.agent_id,
        state: RUN_WORDS[r.status] ?? r.status,
        running: r.status === "queued" || r.status === "running",
        failed: RUN_FAILED.includes(r.status),
        at: r.finished_at ?? r.created_at,
        canStop: r.status === "queued" || r.status === "running",
        canRetry: false,
      })),
  ];
  return rows.sort((a, b) => Number(b.running) - Number(a.running) || Date.parse(b.at) - Date.parse(a.at));
}

/** The top bar's words for the jobs listed: working beats needing a look beats finished. */
export function activitySummary(rows: ActivityRow[]): string {
  const running = rows.filter((r) => r.running).length;
  if (running) return `AI working · ${running}`;
  const failed = rows.filter((r) => r.failed).length;
  if (failed) return `AI needs a look · ${failed}`;
  return `AI finished · ${rows.length}`;
}

/** A label-scoped question reads the latest version, never a pinned historical reading or linked-case view. */
export function readerSelection(
  detail: { label: string; versions: { number: number }[] } | undefined, params: URLSearchParams,
) {
  const latest = detail?.versions.at(-1)?.number;
  if (!detail?.label || !latest || params.has("from") || params.has("reading")) return null;
  if (params.has("v") && params.get("v") !== String(latest)) return null;
  return { labels: [detail.label], title: `${detail.label} (latest)` };
}
