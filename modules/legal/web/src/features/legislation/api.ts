import { api } from "@caseorg/api-client/api";

/* Types and calls for /api/legislation/… and /api/proceedings/<code>/legislation/… (server/legislation). */

/** "empty" before the first import. */
export type ImportStatus = "empty" | "queued" | "downloading" | "parsing" | "ready" | "failed";
export type InstrumentKind = "act" | "regulation";
export type SectionRole = "supporting" | "adverse" | "limiting" | "distinguishing";

/* ---- Jurisdictions (step 7: Ontario, British Columbia, Alberta, law by law) ---- */

export type Jurisdiction = "ca" | "on" | "bc" | "ab";
export type Province = Exclude<Jurisdiction, "ca">;
export type InstrumentSource = "justice_xml" | "ontario_api" | "bclaws_xml" | "a2aj" | "user_file";

export const JURISDICTIONS: { value: Jurisdiction; code: string; name: string; short: string }[] = [
  { value: "ca", code: "CA", name: "Federal", short: "Federal" },
  { value: "on", code: "ON", name: "Ontario", short: "Ontario" },
  { value: "bc", code: "BC", name: "British Columbia", short: "B.C." },
  { value: "ab", code: "AB", name: "Alberta", short: "Alberta" },
];

export const asJurisdiction = (v?: string | null): Jurisdiction | undefined =>
  JURISDICTIONS.some((j) => j.value === v) ? (v as Jurisdiction) : undefined;
export const jurisdictionInfo = (v?: string | null) => JURISDICTIONS.find((j) => j.value === v) ?? JURISDICTIONS[0];

export const SOURCE_LABEL: Record<InstrumentSource, string> = {
  justice_xml: "Justice Canada XML",
  ontario_api: "ontario.ca e-Laws",
  bclaws_xml: "BC Laws XML",
  a2aj: "A2AJ (unofficial text)",
  user_file: "Saved page you imported",
};
export const sourceLabel = (s?: string | null) => (s ? (SOURCE_LABEL[s as InstrumentSource] ?? s) : "");

/** Fields every instrument payload gains in step 7 (optional: older payloads omit them). */
export interface InstrumentProvenance {
  jurisdiction?: Jurisdiction;
  source?: InstrumentSource;
  source_ref?: string;
  source_sha?: string;
  currency_date?: string | null;
  fetched_at?: string | null;
  licence_note?: string;
  /** False when plain text was split into sections automatically. */
  structured?: boolean;
}

export interface LegislationStatus {
  status: ImportStatus | null;
  progress: number;
  message: string;
  commit_sha: string | null;
  incomplete?: boolean;
  imported_at: string | null;
  include_regulations: boolean;
  counts: { acts?: number; regulations?: number; sections?: number } | null;
  licence_note: string;
}

export const isRunning = (s?: ImportStatus | null) => s === "queued" || s === "downloading" || s === "parsing";

export interface InstrumentRow extends InstrumentProvenance {
  id: number;
  kind: InstrumentKind;
  code: string;
  short_title: string;
  citation: string;
  section_count: number;
}

export interface Paged<T> {
  results: T[];
  page: number;
  pages: number;
}

export interface TocEntry {
  id: number;
  label: string;
  heading: string;
  path: string;
  repealed: boolean;
  missing_from_source?: boolean;
}

export interface InstrumentDetail extends InstrumentProvenance {
  id: number;
  kind: InstrumentKind;
  code: string;
  short_title: string;
  long_title?: string;
  citation: string;
  official_url?: string;
  in_force_start?: string | null;
  last_amended?: string | null;
  toc: TocEntry[];
}

export interface SectionDetail {
  id: number;
  instrument: { id: number; code: string; short_title: string; citation: string; official_url: string } & InstrumentProvenance;
  label: string;
  heading: string;
  path: string;
  text: string;
  repealed: boolean;
  missing_from_source?: boolean;
  prev_id: number | null;
  next_id: number | null;
}

export interface SearchHit {
  section_id: number;
  instrument_code: string;
  instrument_title: string;
  jurisdiction?: Jurisdiction;
  label: string;
  heading: string;
  missing_from_source?: boolean;
  repealed?: boolean;
  snippet: { text: string; hit: boolean }[];
}

export interface SectionNote {
  id: number;
  body: string;
  author: string;
  created_at: string;
  updated_at: string;
}

export interface SectionUse {
  id: number;
  role: SectionRole;
  proposition: string;
  note: string;
  /** The allegation's local id (e.g. "A12"), or null when pinned to an argument only. */
  claim: string | null;
  /** The argument, when pinned to one (the server may send just its id). */
  argument: { id: number; title?: string; claim?: string } | number | null;
  changed_since_pinned: boolean;
}

export interface SectionContext {
  notes: SectionNote[];
  uses: SectionUse[];
}

export const SECTION_ROLES: { value: SectionRole; label: string }[] = [
  { value: "supporting", label: "Supporting" },
  { value: "adverse", label: "Adverse" },
  { value: "limiting", label: "Limiting" },
  { value: "distinguishing", label: "Distinguishing" },
];

export const roleLabel = (r: SectionRole) => SECTION_ROLES.find((x) => x.value === r)?.label ?? r;

const qs = (p: Record<string, string | number | undefined | null>) => {
  const s = new URLSearchParams();
  for (const [k, v] of Object.entries(p)) if (v != null && v !== "") s.set(k, String(v));
  const t = s.toString();
  return t ? `?${t}` : "";
};

const post = (body: unknown): RequestInit => ({ method: "POST", body: JSON.stringify(body) });

export const getStatus = () => api<LegislationStatus>("legislation/status");
export const startImport = (include_regulations: boolean) =>
  api<LegislationStatus>("legislation/import", post({ include_regulations }));
export const checkUpdate = () =>
  api<{ latest_sha: string; current_sha: string | null; update_available: boolean; incomplete?: boolean }>("legislation/check-update", post({}));

export const listInstruments = (q: string, kind: string, page: number, jurisdiction?: Jurisdiction) =>
  api<Paged<InstrumentRow>>(`legislation/instruments${qs({ q, kind, jurisdiction, page: page > 1 ? page : null })}`);
export const getInstrument = (id: number) => api<InstrumentDetail>(`legislation/instruments/${id}`);
export const getSection = (id: number) => api<SectionDetail>(`legislation/sections/${id}`);

const base = (code: string) => `proceedings/${encodeURIComponent(code)}/legislation`;

export const searchSections = (
  code: string,
  q: string,
  kind: string,
  instrument: number | undefined,
  page: number,
  jurisdiction?: Jurisdiction,
) => api<Paged<SearchHit>>(`${base(code)}/search${qs({ q, kind, instrument, jurisdiction, page: page > 1 ? page : null })}`);

export const getContext = (code: string, sectionId: number) =>
  api<SectionContext>(`${base(code)}/sections/${sectionId}/context`);
export const addNote = (code: string, sectionId: number, body: string) =>
  api<SectionContext>(`${base(code)}/sections/${sectionId}/notes`, post({ body }));
export const updateNote = (code: string, noteId: number, body: string) =>
  api<SectionContext>(`${base(code)}/notes/${noteId}`, { method: "PATCH", body: JSON.stringify({ body }) });
export const deleteNote = (code: string, noteId: number) =>
  api<SectionContext>(`${base(code)}/notes/${noteId}`, { method: "DELETE" });

export const addUse = (
  code: string,
  sectionId: number,
  body: { claim?: string; argument_id?: number; role: SectionRole; proposition: string; note?: string },
) => api<SectionUse>(`${base(code)}/sections/${sectionId}/uses`, post(body));

/** DELETE …/uses/<id> answers 204 with no body. */
export const deleteUse = (code: string, useId: number) =>
  api<unknown>(`${base(code)}/uses/${useId}`, { method: "DELETE" }).then(
    () => undefined,
    (e: unknown) => {
      if (e instanceof SyntaxError) return undefined; // empty 204 body
      throw e;
    },
  );

/* ---- Provincial catalogue, import, refresh, upload ---- */

export interface CatalogueRow {
  jurisdiction: Province;
  kind: InstrumentKind;
  title: string;
  citation: string;
  ref: string;
  official_url: string;
  currency_date: string | null;
  imported_instrument_id: number | null;
}

export interface Catalogue extends Paged<CatalogueRow> {
  source: string;
  /** True when the list is a live search (BC/AB through A2AJ); false when read from the stored Ontario list. */
  online: boolean;
  /** When the stored list was last downloaded (Ontario), if the server says. */
  refreshed_at?: string | null;
  total?: number;
}

export const getCatalogue = (jurisdiction: Province, q: string, kind: string, page: number) =>
  api<Catalogue>(`legislation/provinces/catalogue${qs({ jurisdiction, q, kind, page: page > 1 ? page : null })}`);

export const refreshCatalogue = (jurisdiction: Province) =>
  api<{ refreshed_at?: string | null; count?: number; detail?: string }>(
    "legislation/provinces/catalogue/refresh",
    post({ jurisdiction }),
  );

/** 201 answer to an import, refresh or upload: the instrument plus an optional note (e.g. the A2AJ fallback). */
export type ImportedInstrument = InstrumentRow & { message?: string; detail?: string };

export const importProvincial = (body: { jurisdiction: Province; ref?: string; citation?: string; prefer?: "official" | "a2aj" }) =>
  api<ImportedInstrument>("legislation/provinces/import", post(body));

export const refreshInstrument = (id: number) => api<ImportedInstrument>(`legislation/instruments/${id}/refresh`, post({}));

export interface UploadForm {
  jurisdiction: Jurisdiction;
  kind: InstrumentKind;
  title: string;
  citation: string;
  official_url: string;
  file: File;
}

export interface SavedPageReview {
  preview_key: string;
  existing_id: number | null;
  previous_title: string;
  section_count: number;
  structured: boolean;
  stats: { created: number; updated: number; deleted: number; kept: number };
  protected_updates: number;
  changed_labels: string[];
  missing_labels: string[];
  samples: { label: string; heading: string; excerpt: string }[];
}

const uploadBody = (f: UploadForm) => {
  const body = new FormData();
  for (const [k, v] of Object.entries(f)) body.append(k, v as string | Blob);
  return body;
};

// A separate preview route cannot accidentally save the page on an older server.
export const previewSavedPage = (f: UploadForm) =>
  api<SavedPageReview>("legislation/provinces/upload/preview", { method: "POST", body: uploadBody(f) });

export const uploadSavedPage = (f: UploadForm, previewKey: string) => {
  const body = uploadBody(f);
  body.append("preview_key", previewKey);
  return api<ImportedInstrument>("legislation/provinces/upload", { method: "POST", body });
};

/** The id of an instrument a 409 points at, under whichever name the server uses. */
export const existingId = (data?: Record<string, unknown>): number | undefined => {
  for (const k of ["imported_instrument_id", "instrument_id", "existing_id", "id"]) {
    const v = data?.[k];
    if (typeof v === "number") return v;
  }
  const inst = data?.instrument as { id?: unknown } | undefined;
  return typeof inst?.id === "number" ? inst.id : undefined;
};
