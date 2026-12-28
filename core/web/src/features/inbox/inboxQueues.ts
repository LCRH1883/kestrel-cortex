/**
 * The Inbox's words, queues and keyboard keys, in one place.
 * Pure, so it can be tested without a browser. The server's status values stay as they are; only the words change.
 */
import type { IntakeStatus } from "./types";

/** What each review status is called everywhere in the app. */
export const STATUS_WORDS: Record<IntakeStatus, string> = {
  unreviewed: "To sort",
  in_review: "Started",
  classified: "Filed",
  deferred: "Set aside",
  out_of_scope: "Not needed",
};

/** A view tab: one review status, files that could not be read, or everything. */
export type Queue = "all" | IntakeStatus | "failed";

export const QUEUE_WORDS: Record<Queue, string> = {
  ...STATUS_WORDS,
  all: "Everything",
  failed: "Could not be read",
};

/** The view tabs, in order; the ones after the fifth wait under "More" (ViewTabs). */
export const QUEUE_TABS: Queue[] = ["unreviewed", "in_review", "classified", "deferred", "all", "out_of_scope", "failed"];

/** How many items a queue holds, from the server's per-status counts; undefined while loading. */
export function queueCount(
  q: Queue,
  counts: Partial<Record<IntakeStatus, number>> | undefined,
  failed: number | undefined,
): number | undefined {
  if (q === "failed") return failed;
  if (!counts) return undefined;
  if (q === "all") return Object.values(counts).reduce<number>((a, b) => a + (b ?? 0), 0);
  return counts[q] ?? 0;
}

/** Which cases the list shows. */
export type Scope = "case" | "unassigned" | "all";
export const SCOPE_WORDS: Record<Scope, string> = { case: "This case", unassigned: "Not in a case", all: "All cases" };

/** One-key decisions on the open item (or the ticked items). Filing in a case uses the form below them. */
export const DECISIONS: { key: string; status: IntakeStatus; label: string }[] = [
  { key: "s", status: "deferred", label: "Set aside" },
  { key: "n", status: "out_of_scope", label: "Not needed" },
  { key: "u", status: "unreviewed", label: "Back to To sort" },
];

export type InboxKey = { kind: "move"; step: 1 | -1 } | { kind: "decide"; status: IntakeStatus } | null;

/**
 * What a key press does in the Inbox: J and K (or ↓ and ↑) move through the list, S, N and U decide.
 * Keys pressed while typing, or with a modifier, do nothing here.
 */
export function inboxKey(e: { key: string; metaKey?: boolean; ctrlKey?: boolean; altKey?: boolean }, typing: boolean): InboxKey {
  if (typing || e.metaKey || e.ctrlKey || e.altKey) return null;
  const k = e.key.length === 1 ? e.key.toLowerCase() : e.key;
  if (k === "j" || k === "ArrowDown") return { kind: "move", step: 1 };
  if (k === "k" || k === "ArrowUp") return { kind: "move", step: -1 };
  const d = DECISIONS.find((x) => x.key === k);
  return d ? { kind: "decide", status: d.status } : null;
}

/** The decisions worth offering for an item in this status (never the status it already has). */
export function decisionsFor(status: IntakeStatus | undefined) {
  return DECISIONS.filter((d) => d.status !== status);
}

/** The next row's index when moving by `step`, staying inside the list; the first row when none is open. */
export function stepIndex(length: number, current: number, step: 1 | -1): number {
  if (length === 0) return -1;
  if (current < 0) return 0;
  return Math.min(length - 1, Math.max(0, current + step));
}

export const INBOX_PAGE_SIZE = 100;

/** Ant Design pages are one-based. Follow the selected row across page and sort changes. */
export function inboxPage(index: number): number {
  return Math.floor(Math.max(0, index) / INBOX_PAGE_SIZE) + 1;
}

/** Includes all result pages, excluding rows filtered out of the list. */
export function visibleChecks(marked: number[], rows: { id: number }[]) {
  const visible = new Set(rows.map(r => r.id));
  return marked.filter(id => visible.has(id));
}

/** Duplicate and privilege checks run after the server caps the acquisition query. */
export function mayHaveMoreRows(count: number, checks: string[]) {
  return count >= 1000 || checks.includes("duplicates") || checks.includes("needs_privilege_review");
}
