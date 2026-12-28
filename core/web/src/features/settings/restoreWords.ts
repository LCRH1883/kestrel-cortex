/** What a restore would change, in words. Pure, tested with node --test. */

export interface LostMark {
  kind: string;
  label: string;
  title: string;
  case: string;
  url: string | null;
}

export interface LostMarks {
  counts: Record<string, number>;
  named: LostMark[];
  /** Not named here: this person may not see them by name (sealed), or they are in no open case. */
  hidden: number;
  /** Set again since. */
  again: number;
}

export interface KindRow {
  model: string;
  kind: string;
  only_now: number;
  changed: number;
  only_in_backup: number;
}

export interface RestorePlan {
  id: string;
  backup_id: number | null;
  made_at: string;
  version: string;
  kinds: KindRow[];
  shared: number;
  marks: LostMarks;
  erased: { cases: number; items: number; named: { model: string; name: string }[] };
  /** null: this computer is not paired with an office server. */
  unsent: { count: number; more?: boolean } | null;
  sign_in_differs: boolean;
  files_away: number;
  files_missing: number;
}

export const WORD = "RESTORE";

const number = (n: number) => n.toLocaleString("en-CA");
export const many = (n: number, one: string, more = `${one}s`) => `${number(n)} ${n === 1 ? one : more}`;

// ---------------------------------------------------------------- what is added, changed and lost, by kind

const KINDS: [string, string][] = [
  ["cases.Proceeding", "Cases"],
  ["documents.EvidenceItem", "Evidence"],
  ["chronology.Event", "Events"],
  ["analysis.FactualProposition", "Facts"],
  ["arguments.Argument", "Arguments"],
  ["cases.PleadingParagraph", "Pleading paragraphs"],
  ["drafts.WorkingDocument", "Drafts and notes"],
  ["tasks.Task", "Tasks"],
  ["cases.Party", "People and organizations"],
  ["correspondence.Correspondence", "Letters"],
  ["correspondence.EmailMessage", "Emails"],
  ["chats.ChatSource", "Chats"],
  ["transcripts.Transcript", "Transcripts"],
  ["testimony.Excerpt", "Excerpts"],
  ["authorities.Authority", "Cases and laws cited"],
  ["applications.Application", "Applications"],
  ["court_calendar.CourtDate", "Court dates"],
  ["binders.Binder", "Binders"],
  ["production.Production", "Productions"],
];
const REST = "Details that belong to these";

export interface KindLine {
  name: string;
  goes: number;
  back: number;
  comes: number;
}

/** One line for each kind people know by name, then all smaller records together. */
export function kindLines(kinds: KindRow[]): KindLine[] {
  const line = (name: string, rows: KindRow[]): KindLine => ({
    name,
    goes: rows.reduce((n, r) => n + r.only_now, 0),
    back: rows.reduce((n, r) => n + r.changed, 0),
    comes: rows.reduce((n, r) => n + r.only_in_backup, 0),
  });
  const known = new Set(KINDS.map(([model]) => model));
  return [
    ...KINDS.map(([model, name]) => line(name, kinds.filter((k) => k.model === model))),
    line(REST, kinds.filter((k) => !known.has(k.model))),
  ].filter((l) => l.goes || l.back || l.comes);
}

// ---------------------------------------------------------------- marks

const MARKS: Record<string, [string, string]> = {
  not_for_court: ["“not for court” mark", "“not for court” marks"],
  sealed: ["seal", "seals"],
  restricted: ["access limit", "access limits"],
  messages_not_for_court: ["“not for court” mark on chat messages", "“not for court” marks on chat messages"],
};

export const markWords = (kind: string) =>
  ({ not_for_court: "Not for court", sealed: "Sealed", restricted: "Access limited", messages_not_for_court: "Messages not for court" })[
    kind
  ] ?? "Marked";

const list = (parts: string[]) =>
  parts.length < 2 ? (parts[0] ?? "") : `${parts.slice(0, -1).join(", ")} and ${parts[parts.length - 1]}`;

export function marksCounted(counts: Record<string, number>): string {
  return list(Object.keys(MARKS).filter((k) => counts[k]).map((k) => many(counts[k], ...MARKS[k])));
}

export function hiddenMarks(hidden: number): string {
  if (!hidden) return "";
  return hidden === 1
    ? "1 is not named here: its file is sealed, or is in no open case."
    : `${number(hidden)} are not named here: their files are sealed, or are in no open case.`;
}

// ---------------------------------------------------------------- problems, most serious first

export interface Problem {
  key: "other_data" | "marks" | "erased" | "unsent" | "files" | "server" | "sign_in";
  /** 0: nothing to count. */
  count: number;
  title: string;
  text: string;
}

export function problems(p: RestorePlan): Problem[] {
  const out: Problem[] = [];
  const add = (key: Problem["key"], count: number, title: string, text: string) => out.push({ key, count, title, text });
  if (!p.shared) {
    add("other_data", 0, "This backup holds other data", "None of its records are on this computer. Everything here would go.");
  }
  const marks = Object.values(p.marks.counts).reduce((a, b) => a + b, 0);
  if (marks) {
    add("marks", marks, `${marksCounted(p.marks.counts)} will be gone`,
      `${marks === 1 ? "It was" : "They were"} set after the backup. The app keeps the list, so you can set ${marks === 1 ? "it" : "them"} again.`);
  }
  const erased = p.erased.cases + p.erased.items;
  if (erased) {
    const what = list([
      p.erased.cases ? many(p.erased.cases, "case") : "",
      p.erased.items ? many(p.erased.items, "evidence file") : "",
    ].filter(Boolean));
    add("erased", erased, `${what} erased for good will come back`, "Erase again what must not be here.");
  }
  if (p.unsent?.count) {
    add("unsent", p.unsent.count, `${number(p.unsent.count)}${p.unsent.more ? " or more" : ""} ${p.unsent.count === 1 && !p.unsent.more ? "change was" : "changes were"} never sent to the office server`,
      "After the restore, only the safety backup has them.");
  }
  if (p.files_away || p.files_missing) {
    const n = p.files_away + p.files_missing;
    add("files", n, `${many(n, "evidence file")} ${n === 1 ? "is" : "are"} not in this backup`,
      "They were on a drive that was away, or missing when it was made. Files that are on this computer stay.");
  }
  if (p.unsent) {
    add("server", 0, "What reached the office server is not undone",
      "Sync stops, and you pair this computer again. Then the server’s later changes come back.");
  }
  if (p.sign_in_differs) {
    add("sign_in", 0, "Your sign-in goes back too", "Use the name and password you had when the backup was made.");
  }
  return out;
}

// ---------------------------------------------------------------- steps

export const STEPS: [string, string][] = [
  ["backup", "Read the backup to the end"],
  ["evidence", "Check the evidence files on this computer"],
  ["unpack", "Unpack the backup’s database beside yours"],
  ["compare", "Compare the two"],
];

export type StepState = "done" | "now" | "waiting";
export const STEP_WORDS: Record<StepState, string> = { done: "Done", now: "Now", waiting: "Waiting" };

export function stepStates(step: string): StepState[] {
  const at = step === "done" ? STEPS.length : Math.max(0, STEPS.findIndex(([key]) => key === step));
  return STEPS.map((_, i) => (i < at ? "done" : i === at ? "now" : "waiting"));
}
