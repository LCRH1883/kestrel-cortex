import { formatDate } from "@caseorg/ui/time/zoneTime.ts";

/**
 * The case home (Overview → Home): the numbered "Next steps" and the "Needs your attention" list, worked out from
 * counts the app already has. Pure, so the wording and order can be tested without a browser.
 * Every state is a word plus an icon in the UI; colour is never the only signal.
 */

export type StepState = "done" | "waiting" | "progress" | "todo";

export interface StepLink {
  label: string;
  to: string;
}

export interface HomeStep {
  key: string;
  title: string;
  state: StepState;
  /** The state in words: "Done", "7 waiting", "Not started". */
  stateText: string;
  /** A count or fact beside the step, e.g. "142 items". */
  detail?: string;
  link?: StepLink;
  /** "add" opens the Add window instead of following a link. */
  action?: "add";
}

/** The parts of the intake answers the pleading step needs. */
export interface PleadingLike {
  label: string;
  can_answer: boolean;
  responses: unknown[];
}
export interface DraftLike {
  title: string;
  /** Set once filed (any truthy value). */
  filed: unknown;
  form: string;
  gaps: unknown[];
}

export type PleadingState =
  | { kind: "answer"; label: string }
  | { kind: "missing"; title: string; count: number }
  | { kind: "filed" }
  | { kind: "started" }
  | { kind: "none" };

/** Where the pleadings stand: a claim served on us to answer comes before finishing a draft of our own. */
export function pleadingState(pleadings: PleadingLike[], drafts: DraftLike[]): PleadingState {
  const unanswered = pleadings.find((p) => p.can_answer && p.responses.length === 0);
  if (unanswered) return { kind: "answer", label: unanswered.label };
  const open = [...drafts]
    .sort((a, b) => Number(a.form === "nocc") - Number(b.form === "nocc"))
    .find((d) => !d.filed && d.gaps.length > 0);
  if (open) return { kind: "missing", title: open.title, count: open.gaps.length };
  if (drafts.some((d) => d.filed)) return { kind: "filed" };
  if (pleadings.length || drafts.length) return { kind: "started" };
  return { kind: "none" };
}

export interface HomeInput {
  code: string;
  /** Undefined while still loading. */
  evidence?: number;
  inboxWaiting?: number;
  claims: number;
  events?: number;
  /** Claim elements with nothing recorded to prove them, and where they are listed. */
  unproved?: { count: number; to: string };
  pleading?: PleadingState;
}

const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
const CHECKING = "Checking…";

/** The guided steps, in the order the work usually goes. */
export function homeSteps(i: HomeInput): HomeStep[] {
  const c = `/c/${encodeURIComponent(i.code)}`;
  const steps: HomeStep[] = [];

  steps.push(
    i.evidence === undefined
      ? { key: "evidence", title: "Add your evidence", state: "todo", stateText: CHECKING }
      : i.evidence > 0
        ? { key: "evidence", title: "Add your evidence", state: "done", stateText: "Done", detail: plural(i.evidence, "item"), link: { label: "Open evidence", to: `${c}/evidence` } }
        : { key: "evidence", title: "Add your evidence", state: "todo", stateText: "Not started", action: "add", link: { label: "Add files", to: "" } },
  );

  steps.push(
    i.inboxWaiting === undefined
      ? { key: "inbox", title: "Sort what is in the Inbox", state: "todo", stateText: CHECKING }
      : i.inboxWaiting > 0
        ? { key: "inbox", title: "Sort what is in the Inbox", state: "waiting", stateText: `${i.inboxWaiting} waiting`, link: { label: "Open the Inbox", to: `${c}/inbox` } }
        : { key: "inbox", title: "Sort what is in the Inbox", state: i.evidence ? "done" : "todo", stateText: "Nothing waiting" },
  );

  steps.push(
    i.claims > 0
      ? { key: "claims", title: "Record the claims", state: "done", stateText: "Done", detail: plural(i.claims, "claim"), link: { label: "Open claims", to: `${c}/claims` } }
      : { key: "claims", title: "Record the claims", state: "todo", stateText: "Not started", link: { label: "Open claims", to: `${c}/claims` } },
  );

  steps.push(
    i.events === undefined
      ? { key: "chronology", title: "Build the chronology", state: "todo", stateText: CHECKING }
      : i.events > 0
        ? { key: "chronology", title: "Build the chronology", state: "progress", stateText: "In progress", detail: plural(i.events, "event"), link: { label: "Open the chronology", to: `${c}/chronology` } }
        : { key: "chronology", title: "Build the chronology", state: "todo", stateText: "Not started", link: { label: "Open the chronology", to: `${c}/chronology` } },
  );

  const proof = "Link evidence to each claim";
  steps.push(
    i.claims === 0
      ? { key: "proof", title: proof, state: "todo", stateText: "After the claims" }
      : i.unproved === undefined
        ? { key: "proof", title: proof, state: "todo", stateText: CHECKING }
        : i.unproved.count > 0
          ? { key: "proof", title: proof, state: "waiting", stateText: `${i.unproved.count} not linked yet`, link: { label: "Show them", to: i.unproved.to } }
          : { key: "proof", title: proof, state: "done", stateText: "All parts linked", link: { label: "Open claims", to: `${c}/claims` } },
  );

  const p = i.pleading;
  const docs = `${c}/documents`;
  const title = "Answer or draft the pleadings";
  steps.push(
    !p
      ? { key: "pleadings", title, state: "todo", stateText: CHECKING }
      : p.kind === "answer"
        ? { key: "pleadings", title, state: "waiting", stateText: `${p.label} to answer`, link: { label: "See below", to: "#pleadings" } }
        : p.kind === "missing"
          ? { key: "pleadings", title, state: "progress", stateText: "Draft started", detail: `${p.title}: ${plural(p.count, "item")} still missing`, link: { label: "See below", to: "#pleadings" } }
          : p.kind === "filed"
            ? { key: "pleadings", title, state: "done", stateText: "Filed", link: { label: "Open court documents", to: docs } }
            : p.kind === "started"
              ? { key: "pleadings", title, state: "progress", stateText: "In progress", link: { label: "See below", to: "#pleadings" } }
              : { key: "pleadings", title, state: "todo", stateText: "Not started", link: { label: "Add a pleading", to: `${docs}?add=1` } },
  );

  return steps.map((s, n) => ({ ...s, title: `${n + 1}. ${s.title}` }));
}

/** The step to do next: the first not done; none when all are done or still being counted. */
export function nextStep(steps: HomeStep[]): HomeStep | undefined {
  const open = steps.find((s) => s.state !== "done");
  // A later step must not stand in while an earlier one is being counted: the button would change under the pointer.
  return open?.link && open.stateText !== CHECKING ? open : undefined;
}

export type Tone = "warn" | "error" | "info";

export interface AttentionRow {
  key: string;
  tone: Tone;
  text: string;
  link: StepLink;
}

export interface AttentionInput {
  code: string;
  /** Open tasks past their due date, oldest first (only the first few are listed one by one). */
  overdue: { id: number; title: string; due_date: string | null }[];
  overdueCount: number;
  /** Open tasks due in the next seven days, not yet overdue. */
  dueSoon: number;
  /** Files in this case whose text could not be read. */
  failed: number;
  /** Copies without the privilege tag or restriction of their original. */
  unprotected?: number;
  /** AI suggestions waiting for a decision (Inbox → AI suggestions). */
  suggested?: number;
  /** Analysis overview sections by key: how many, and where the list is. */
  sections: Partial<Record<string, { count: number; to: string }>>;
}

const SHOWN_TASKS = 3;

/** What needs a decision or a fix now, most urgent first. Empty when nothing does. */
export function attentionRows(i: AttentionInput): AttentionRow[] {
  const c = `/c/${encodeURIComponent(i.code)}`;
  const rows: AttentionRow[] = [];
  for (const t of i.overdue.slice(0, SHOWN_TASKS)) {
    rows.push({
      key: `task:${t.id}`,
      tone: "warn",
      text: `${t.title}, overdue${t.due_date ? ` since ${formatDate(t.due_date)}` : ""}`,
      link: { label: "Open the task", to: `${c}/tasks?id=${t.id}` },
    });
  }
  if (i.overdueCount > SHOWN_TASKS) {
    rows.push({ key: "tasks:more", tone: "warn", text: `${plural(i.overdueCount - SHOWN_TASKS, "more overdue task")}`, link: { label: "Open tasks", to: `${c}/tasks` } });
  }
  if (i.dueSoon > 0) {
    rows.push({ key: "tasks:soon", tone: "info", text: `${plural(i.dueSoon, "task")} due in the next 7 days`, link: { label: "Open tasks", to: `${c}/tasks` } });
  }
  if (i.failed > 0) {
    rows.push({ key: "failed", tone: "error", text: `${plural(i.failed, "file")} could not be read`, link: { label: "See why", to: `${c}/inbox` } });
  }
  if (i.unprotected) {
    const n = i.unprotected;
    rows.push({
      key: "copies",
      tone: "warn",
      text: `${plural(n, "copy", "copies")} without ${n === 1 ? "its original’s" : "their originals’"} privilege tag or restriction`,
      link: { label: "Review", to: `${c}/case?copies=1` },
    });
  }
  if (i.suggested) {
    rows.push({
      key: "suggestions",
      tone: "info",
      text: `${plural(i.suggested, "AI suggestion")} to accept or reject`,
      link: { label: "Review", to: `${c}/suggestions` },
    });
  }
  const s = i.sections;
  const add = (key: string, tone: Tone, text: (n: number) => string, label: string) => {
    const sec = s[key];
    if (sec && sec.count > 0) rows.push({ key, tone, text: text(sec.count), link: { label, to: sec.to } });
  };
  add("contradictions", "warn", (n) => `${plural(n, "possible inconsistency", "possible inconsistencies")} to review`, "Review");
  add("disputed_chronology", "warn", (n) => `${plural(n, "disputed event")} in the chronology`, "Show");
  add("gaps", "info", (n) => `${plural(n, "open gap")} in the proof`, "Show");
  add("unreviewed", "info", (n) => `${plural(n, "suggested link")} to review`, "Review");
  add("missing_paper", "info", (n) => `${plural(n, "cited page")} not in a binder yet`, "Show");
  return rows;
}

/** Whether an ISO date (YYYY-MM-DD) falls within `days` days after `today`, today included. */
export function dueWithin(due: string | null, today: string, days: number): boolean {
  if (!due) return false;
  const d = Date.parse(`${due}T00:00:00Z`);
  const t = Date.parse(`${today}T00:00:00Z`);
  return d >= t && d <= t + days * 86_400_000;
}
