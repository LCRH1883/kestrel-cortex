import type { Proceeding } from "@caseorg/api-client/api";
import type { FacetField, FacetValue } from "@caseorg/ui/lists/FilterBar";
import { formatDate } from "@caseorg/ui/time/zoneTime";
import { METHODS } from "./types";

const KINDS = [
  { value: "pdf", label: "PDF" },
  { value: "docx", label: "Word" },
  { value: "html", label: "HTML" },
  { value: "markdown", label: "Markdown" },
  { value: "image", label: "Image" },
  { value: "email", label: "Email" },
  { value: "mailbox", label: "Mailbox" },
  { value: "other", label: "Other" },
];

const AGES = [
  { value: "1d", label: "Last 24 hours" },
  { value: "7d", label: "Last 7 days" },
  { value: "30d", label: "Last 30 days" },
  { value: "older30", label: "Older than 30 days" },
];

const CHECKS = [
  { value: "no_case", label: "Not in a case yet" },
  { value: "needs_privilege_review", label: "Needs a privilege check" },
  { value: "duplicates", label: "Possible duplicates" },
] as const;

export type CheckKey = (typeof CHECKS)[number]["value"];

/** The Inbox's filters, as they are kept for the person. */
export interface Filters {
  proceeding?: string;
  source?: string;
  received_from: string;
  batch?: number;
  age?: string;
  kind?: string;
  q: string;
  checks: CheckKey[];
}

export const NO_FILTERS: Filters = { received_from: "", q: "", checks: [] };

/** How many filters are set. */
export function filterCount(f: Filters): number {
  return (
    [f.proceeding, f.source, f.received_from, f.batch, f.age, f.kind, f.q].filter(Boolean).length + f.checks.length
  );
}

/** The "+ Filter" menu. "Received from" and the search are typed, so they are not in it. */
export function fileFields({ allCases, proceedings, batches }: {
  /** All cases are shown, so a case can be picked. */
  allCases: boolean;
  proceedings: Proceeding[];
  batches: { id: number; label: string; created_at: string }[];
}): FacetField[] {
  const one = { multiple: false };
  return [
    ...(allCases ? [{ key: "proceeding", label: "Case", section: "Case", ...one,
      options: proceedings.map((p) => ({ value: p.code, label: `${p.code} · ${p.title}` })) }] : []),
    { key: "checks", label: "To check", section: "To check", options: [...CHECKS] },
    { key: "kind", label: "File type", section: "File type", ...one, options: KINDS },
    { key: "age", label: "Added", section: "Added", ...one, options: AGES },
    { key: "source", label: "How it was obtained", section: "How it was obtained", ...one, options: METHODS },
    ...(batches.length ? [{ key: "batch", label: "Added together", section: "Added together (import)", ...one,
      options: batches.map((b) => ({ value: String(b.id), label: `${b.label} · ${formatDate(b.created_at)}` })) }] : []),
  ];
}

export function filterValue(f: Filters): FacetValue {
  const one = (v?: string | number) => (v ? [String(v)] : []);
  return { proceeding: one(f.proceeding), checks: f.checks, kind: one(f.kind), age: one(f.age), source: one(f.source), batch: one(f.batch) };
}

export function withFacet(f: Filters, value: FacetValue, key: string): Filters {
  const chosen = value[key] ?? [];
  if (key === "checks") return { ...f, checks: chosen as CheckKey[] };
  if (key === "batch") return { ...f, batch: chosen[0] ? Number(chosen[0]) : undefined };
  return { ...f, [key]: chosen[0] };
}
