/**
 * Productions screen words: what each entry's status says, which fixes a problem offers, what the toolbar and the
 * ⋯ menu allow and why not. Pure functions (no React), so they can be tested without a browser. State is always a
 * word (and an icon in the screen), never a colour alone.
 */
import { formatDate } from "@caseorg/ui/time/zoneTime.ts";
import type { Delivery, DeliveryMethod, EditionDetail, EditionSummary, EntryRow, ItemProductionStatus, LeakFinding,
  Preflight, Problem, ProductionRow } from "./types.ts";

export type EntryState = "produced" | "blocked" | "warning" | "ready" | "unchecked" | "unavailable";

export interface EntryStatus {
  state: EntryState;
  /** Short words for the grid's Status column. */
  text: string;
}

/** The problems the last check found for one entry. */
export function problemsFor(preflight: Preflight | undefined, entryId: number): { blockers: Problem[]; warnings: Problem[] } {
  if (!preflight) return { blockers: [], warnings: [] };
  return {
    blockers: preflight.blockers.filter((p) => p.entry_id === entryId),
    warnings: preflight.warnings.filter((p) => p.entry_id === entryId),
  };
}

export function entryStatus(entry: EntryRow, edition: Pick<EditionSummary, "frozen">, preflight?: Preflight): EntryStatus {
  if (edition.frozen) {
    return { state: "produced", text: "Produced" };
  }
  if (!entry.available) return { state: "unavailable", text: "Not available" };
  if (!preflight) return { state: "unchecked", text: "Not checked yet" };
  const { blockers, warnings } = problemsFor(preflight, entry.id);
  if (blockers.length) {
    return { state: "blocked", text: blockers.length === 1 ? "1 problem" : `${blockers.length} problems` };
  }
  if (warnings.length) return { state: "warning", text: "Check by eye" };
  return { state: "ready", text: "Ready" };
}

export type FixKey = "make_pdf" | "use_original" | "mark_as_evidence";

/** The buttons a problem offers, in plain words. */
export function problemFixes(problem: Problem): { key: FixKey; label: string }[] {
  const fixes: { key: FixKey; label: string }[] = [];
  for (const action of problem.actions ?? []) {
    if (action === "make_pdf") fixes.push({ key: "make_pdf", label: "Make PDF" });
    if (action === "use_original") fixes.push({ key: "use_original", label: "Use original" });
  }
  if (problem.code === "not_evidence") fixes.push({ key: "mark_as_evidence", label: "Mark as evidence first" });
  return fixes;
}

/** Where "Mark as evidence first" goes: correspondence opens the letter, a court document the register. */
export function markAsEvidencePath(code: string, label: string): string {
  const c = encodeURIComponent(code);
  return /^COR-/i.test(label) ? `/c/${c}/correspondence/${encodeURIComponent(label)}` : `/c/${c}/documents`;
}

export interface Control {
  disabled: boolean;
  /** Why it can't be used now (tooltip and accessible name). */
  reason?: string;
}

/** The four toolbar controls: Add documents, Check, Freeze, Export. */
export function toolbarControls(edition: EditionDetail | undefined, preflight: Preflight | undefined) {
  const none: Control = { disabled: true, reason: "Choose or start a production first." };
  if (!edition) return { add: none, check: none, freeze: none, export: none };
  const frozen: Control = { disabled: true, reason: `Edition ${edition.number} is frozen and never changes. Make a new edition to change it.` };
  const draftOnly: Control = { disabled: true, reason: "Freeze the edition first; only a frozen edition can be exported." };
  const empty = edition.entries.length === 0;
  return {
    add: edition.frozen ? frozen : { disabled: false },
    check: edition.frozen ? { disabled: true, reason: "A frozen edition was checked when it was frozen." }
      : empty ? { disabled: true, reason: "Add documents first." } : { disabled: false },
    freeze: edition.frozen ? { disabled: true, reason: `Edition ${edition.number} is already frozen.` }
      : empty ? { disabled: true, reason: "Add documents first." }
      : preflight && !preflight.can_freeze
        ? { disabled: true, reason: preflight.blockers.length === 1 ? "Fix the 1 problem first." : `Fix the ${preflight.blockers.length} problems first.` }
        : { disabled: false },
    export: edition.frozen ? { disabled: false } : draftOnly,
  };
}

export type MoreKey = "new_edition" | "private_log" | "record_sent";

/** The ⋯ menu: New edition, Private log, Record that I sent this (frozen editions only). */
export function moreMenu(production: ProductionRow | undefined, edition: EditionDetail | undefined): { key: MoreKey; label: string; disabled: boolean; reason?: string }[] {
  const draft = production?.editions.find((e) => !e.frozen);
  const lastFrozen = production?.editions.filter((e) => e.frozen).at(-1);
  return [
    {
      key: "new_edition",
      label: "New edition…",
      disabled: !production || !!draft || !lastFrozen,
      reason: !production ? "Choose a production first."
        : draft ? `Edition ${draft.number} is still a draft. Freeze it or keep working in it.`
        : !lastFrozen ? "Freeze the first edition before starting another." : undefined,
    },
    {
      key: "private_log",
      label: "Private log…",
      disabled: !edition?.frozen,
      reason: edition?.frozen ? undefined : "Only a frozen edition has a private log.",
    },
    {
      key: "record_sent",
      label: "Record that I sent this…",
      disabled: !edition?.frozen,
      reason: !edition ? "Choose a production first."
        : edition.frozen ? undefined : "Freeze the edition first; only a frozen edition can be sent.",
    },
  ];
}

/** The freeze confirmation, in plain words. */
export function freezeWords(production: Pick<ProductionRow, "title">, edition: Pick<EditionDetail, "number" | "entries">): { title: string; body: string[]; ok: string } {
  const n = edition.entries.length;
  return {
    title: `Freeze edition ${edition.number} of “${production.title}”?`,
    body: [
      `The ${n === 1 ? "document" : `${n} documents`} get${n === 1 ? "s its" : " their"} production number${n === 1 ? "" : "s"} (P-…) now.`,
      "A frozen edition never changes: you can't add, remove or swap anything in it afterwards.",
      "To correct it later, make a new edition. This one stays exactly as it is.",
    ],
    ok: "Freeze",
  };
}

/** A refused export (the leak check found something private): a heading and one sentence per finding. */
export function leakWords(findings: LeakFinding[]): { heading: string; lines: string[] } {
  return {
    heading: findings.length === 1
      ? "The folder was not made: the check found 1 thing that must not leave your hands."
      : `The folder was not made: the check found ${findings.length} things that must not leave your hands.`,
    lines: findings.map((f) => f.message),
  };
}

/** The inspector's production status of an item, one line per version. */
export function itemStatusLines(status: ItemProductionStatus): string[] {
  const many = status.versions.length > 1;
  return status.versions.flatMap((v) => v.statuses.map((s) => (many ? `Version ${v.version}: ${s.text}` : s.text)));
}

/** Generated copies remain reviewable if the item's redaction tag is removed. */
export function redactionCandidates(status: ItemProductionStatus): number[] {
  return status.versions
    .filter((v) => !v.redaction_confirmed && (status.needs_redaction || v.generated_redaction))
    .map((v) => v.version);
}

/** The left panel's second line for an edition: "Draft · 9 documents", "Sent 5 Oct 2026 · 9 documents". */
export function editionMeta(e: EditionSummary): string {
  const docs = `${e.entry_count} ${e.entry_count === 1 ? "document" : "documents"}`;
  return `${!e.frozen ? "Draft" : e.sent_on ? `Sent ${formatDate(e.sent_on)}` : "Frozen, not sent yet"} · ${docs}`;
}

/** Whether, and when, a frozen edition was sent: "Not recorded as sent" until the user records it. */
export function sentWords(e: Pick<EditionSummary, "frozen" | "sent_on">): string {
  if (!e.frozen) return "";
  return e.sent_on ? `Sent on ${formatDate(e.sent_on)}` : "Not recorded as sent";
}

/** One delivery record as a sentence. */
export function deliveryLine(d: Pick<Delivery, "delivered_on" | "method_label" | "recipient">): string {
  return `${formatDate(d.delivered_on)} · ${d.method_label} · to ${d.recipient}`;
}

export const DELIVERY_METHODS: { value: DeliveryMethod; label: string }[] = [
  { value: "email", label: "Email" },
  { value: "mail", label: "Mail" },
  { value: "courier", label: "Courier" },
  { value: "hand", label: "By hand" },
  { value: "file_share", label: "File sharing link" },
  { value: "other", label: "Other" },
];

/** The "Record that I sent this" form: what still stops it being saved, in plain words ("" when it can be saved). */
export function deliveryProblem(form: { delivered_on: string; method: string; recipient: string }, frozenOn: string | null, today: string): string {
  if (!form.delivered_on) return "Enter the date you sent it.";
  if (form.delivered_on > today) return "The date sent can't be in the future.";
  if (frozenOn && form.delivered_on < frozenOn) return `The date sent can't be before the edition was frozen (${formatDate(frozenOn)}).`;
  if (!form.method) return "Choose how you sent it.";
  if (!form.recipient.trim()) return "Say who you sent it to.";
  return "";
}

/** The evidence inspector links either to a list of items or to one exact version. */
export function productionAddSelection(params: URLSearchParams) {
  const labels = params.get("add")?.split(",").filter(Boolean) ?? [];
  const number = Number(params.get("add-version"));
  const version = labels.length === 1 && Number.isSafeInteger(number) && number > 0
    ? { label: labels[0], number } : undefined;
  return { labels, version };
}
