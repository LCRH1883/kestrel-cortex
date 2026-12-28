// Reports (Print & share → Reports): Word, Excel and PDF files of chosen chronology events.
// Server: analysis/services/reports.py. A report is made with POST exports (kind = a report kind) and listed with
// the other exports; POST reports/preview gives the first page as HTML and the counts the form shows.
// No React here, so node --test can check the rules (reportsApi.test.ts).

export type ReportKind =
  | "events_by_issue"
  | "detailed_chronology"
  | "chronology_table"
  | "events_spreadsheet"
  | "people_with_events"
  | "document_list"
  | "exhibit_list"
  | "places_and_things"
  | "transcript_excerpts";
export type ReportFormat = "docx" | "xlsx" | "pdf";
export type ReportColumn = "date" | "event" | "kind" | "issues" | "people" | "sources" | "dispute" | "tags" | "notes";

/** The chronology filter definition (as the chronology list asks for it, plus dates, text and tags). */
export interface EventFilters {
  view_id?: number; // a saved chronology view (CF1); its definition replaces the filters below
  claim?: string;
  kind?: "core" | "context";
  date_from?: string;
  date_to?: string;
  text?: string;
  tags?: string[];
  party?: number[];
}

export interface ReportOptions {
  link_cites: boolean;
  zip_documents: boolean;
  quote_sources: boolean;
  include_notes: boolean;
  empty_issues: boolean;
  header_line: string;
  columns?: ReportColumn[];
  people?: number[];
}

export interface ReportRequest {
  kind: ReportKind;
  audience: "private" | "shareable";
  title?: string;
  filters: EventFilters;
  options: ReportOptions;
  formats: ReportFormat[];
}

export interface ReportPreview {
  title: string;
  html: string; // escaped text in fixed tags, made by the server
  row_count: number;
  omitted_count: number; // app only
  undated_left_out: number;
  filters: string[];
}

export const REPORTS: { value: ReportKind; label: string; formats: ReportFormat[]; hint: string }[] = [
  { value: "events_by_issue", label: "Events by issue", formats: ["docx"], hint: "Each issue in order, with its events and cites." },
  { value: "detailed_chronology", label: "Detailed chronology", formats: ["docx"], hint: "Every event with its people, issues and sources." },
  { value: "chronology_table", label: "Chronology table", formats: ["docx", "pdf"], hint: "A table with the columns you choose." },
  { value: "events_spreadsheet", label: "Events spreadsheet", formats: ["xlsx"], hint: "One row per event, for sorting and filtering." },
  { value: "people_with_events", label: "People with events", formats: ["docx"], hint: "Each person with the events they take part in." },
  { value: "document_list", label: "Document list", formats: ["docx", "xlsx"], hint: "The documents the events cite." },
  { value: "exhibit_list", label: "Exhibit list", formats: ["docx", "xlsx"], hint: "Cited documents with exhibit numbers or case labels." },
  { value: "places_and_things", label: "Places and things", formats: ["docx", "xlsx"], hint: "Each place or thing with its events and how it is involved." },
  { value: "transcript_excerpts", label: "Excerpts for court", formats: ["docx", "xlsx"], hint: "Excerpts by witness with page:line, side and issues." },
];

export const REPORT_KINDS = new Set<string>(REPORTS.map((r) => r.value));
export const isReportKind = (kind: string): kind is ReportKind => REPORT_KINDS.has(kind);

export const FORMAT_BADGE: Record<ReportFormat | "zip", string> = { docx: "DOCX", xlsx: "XLSX", pdf: "PDF", zip: "ZIP" };

export const COLUMN_LABEL: Record<ReportColumn, string> = {
  date: "Date",
  event: "Event",
  kind: "Kind",
  issues: "Issues",
  people: "People",
  sources: "Sources",
  dispute: "Dispute",
  tags: "Tags",
  notes: "Notes",
};

export const DEFAULT_COLUMNS: Partial<Record<ReportKind, ReportColumn[]>> = {
  chronology_table: ["date", "event", "issues", "sources"],
  events_spreadsheet: ["date", "event", "kind", "issues", "people", "sources", "dispute", "tags"],
};

export const DEFAULT_OPTIONS: ReportOptions = {
  link_cites: true,
  zip_documents: false,
  quote_sources: true,
  include_notes: false,
  empty_issues: true,
  header_line: "",
};

export const OPTION_LABELS: { key: keyof Omit<ReportOptions, "header_line" | "columns" | "people">; label: string; only?: ReportKind[] }[] = [
  { key: "link_cites", label: "Link each cite to its document" },
  { key: "zip_documents", label: "Include a zip of cited documents" },
  { key: "quote_sources", label: "Quote the source text in brackets" },
  { key: "include_notes", label: "Include notes" },
  { key: "empty_issues", label: "Show issues with no events", only: ["events_by_issue"] },
];

export function reportInfo(kind: ReportKind) {
  return REPORTS.find((r) => r.value === kind) ?? REPORTS[0];
}

/** Drop empty filters so the stored request says only what was chosen. */
export function cleanFilters(f: EventFilters): EventFilters {
  const out: EventFilters = {};
  if (f.view_id) out.view_id = f.view_id;
  if (f.claim) out.claim = f.claim;
  if (f.kind) out.kind = f.kind;
  if (f.date_from) out.date_from = f.date_from;
  if (f.date_to) out.date_to = f.date_to;
  const text = (f.text ?? "").trim();
  if (text) out.text = text;
  if (f.tags?.length) out.tags = f.tags;
  if (f.party?.length) out.party = f.party;
  return out;
}

/** The request the form sends. Shareable never asks for notes (the server also refuses to include them). */
export function buildRequest(
  kind: ReportKind,
  audience: "private" | "shareable",
  filters: EventFilters,
  options: ReportOptions,
  formats?: ReportFormat[],
): ReportRequest {
  const info = reportInfo(kind);
  const opts: ReportOptions = { ...options, header_line: options.header_line.trim() };
  if (audience === "shareable") opts.include_notes = false;
  const cols = DEFAULT_COLUMNS[kind];
  if (cols) {
    const chosen = (opts.columns ?? cols).filter((c) => audience === "private" || c !== "notes");
    opts.columns = chosen.length ? chosen : cols;
  } else {
    delete opts.columns;
  }
  if (kind !== "people_with_events") delete opts.people;
  const fm = (formats ?? info.formats).filter((f) => info.formats.includes(f));
  return { kind, audience, filters: cleanFilters(filters), options: opts, formats: fm.length ? fm : info.formats };
}

/** "Shareable leaves out 2 “not for court” items" (app only). */
export function omittedLine(n: number): string {
  if (n <= 0) return "Nothing is left out for this audience.";
  return n === 1 ? "Shareable leaves out 1 “not for court” item." : `Shareable leaves out ${n} “not for court” items.`;
}

export function countLine(p: Pick<ReportPreview, "row_count" | "undated_left_out">): string {
  const events = p.row_count === 1 ? "1 event" : `${p.row_count} events`;
  return p.undated_left_out > 0 ? `${events} · ${p.undated_left_out} undated left out` : events;
}

/** The format badges of a ready report's files (DOCX, XLSX, PDF, ZIP), in file order. */
export function fileBadges(files: { name: string }[]): string[] {
  const out: string[] = [];
  for (const f of files) {
    const ext = f.name.split(".").pop()?.toLowerCase() as ReportFormat | "zip" | undefined;
    const badge = ext && FORMAT_BADGE[ext];
    if (badge && !out.includes(badge)) out.push(badge);
  }
  return out;
}

/** The "Which events" tabs: All events, then the user's saved chronology views, each with the grid's count. */
export function viewTabs(
  views: { id: number; name: string; starred?: boolean }[],
  counts: Record<number, number> | undefined,
  total: number | undefined,
): { key: string; label: string; count?: number; starred?: boolean }[] {
  return [
    { key: "all", label: "All events", count: total },
    ...views.map((v) => ({ key: String(v.id), label: v.name, count: counts?.[v.id], starred: v.starred })),
  ];
}

/** The open tab: the chosen view when it is still saved, else All events. */
export function activeViewTab(viewId: number | undefined, views: { id: number }[] | undefined): string {
  return viewId && (!views || views.some((v) => v.id === viewId)) ? String(viewId) : "all";
}
