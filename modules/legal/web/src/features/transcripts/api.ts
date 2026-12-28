import type { QueryClient } from "@tanstack/react-query";
import { api, apiDelete, apiUrl } from "@caseorg/api-client/api";
import type { ExcerptCounts } from "./transcriptList";
import type { LineRow, Ref } from "./transcriptView";

const enc = encodeURIComponent;
const T = (code: string) => `proceedings/${enc(code)}/transcripts`;
const X = (code: string) => `proceedings/${enc(code)}/testimony`;

export interface Layout {
  page_count: number;
  line_count: number;
  lines_per_page: number;
  wrapped: number;
  unexplained: number;
  warnings: { code: string; message: string }[];
  layout_version: number;
}

export interface Transcript {
  id: number;
  label: string;
  title: string;
  evidence_label: string;
  version: number;
  witness: { id: number; name: string } | null;
  taken_on: string | null;
  page_count: number;
  line_count: number;
  first_page: number;
  last_page: number;
  layout: Layout;
  unexplained: number;
  created_at: string;
}

export interface TranscriptDetail extends Transcript {
  lines: LineRow[];
  unexplained_lines: { page_index: number; source_line: number; text: string }[];
}

export interface LayoutCheck extends Layout {
  source: "text" | "pdf";
  label: string;
  title: string;
  first_page: number | null;
  last_page: number | null;
  sample: { page: number; line: number; speaker: string; text: string }[];
  unexplained_lines: { page_index: number; source_line: number; text: string }[];
  already: number[];
}

export interface Excerpt {
  id: number;
  transcript_id: number;
  from: Ref;
  to: Ref;
  range: string;
  cite: string;
  side: "ours" | "theirs";
  note: string;
  imported: boolean;
  issues: { local_id: string; title: string }[];
}

export interface Cite {
  event_id: number;
  description: string;
  date_label: string;
  anchor_id: number;
  from: Ref;
  to: Ref;
  cite: string;
}

/** A claim (or a fact under one) linked to lines of this reading. */
export interface LineLink {
  use_id: number;
  /** Null when the link is to a fact only. */
  claim: string | null;
  target: string;
  title: string;
  direction: "supports" | "contradicts" | "context";
  direction_label: string;
  from: Ref;
  to: Ref;
  range: string;
  quote: string;
  /** A transcript's lines without the file's line numbers, to show instead of `quote`. */
  words?: string;
}

export interface Exhibit {
  name: string;
  at: Ref[];
  count: number;
  court_exhibit_id: number | null;
  evidence: { label: string; title: string } | null;
}

export const transcriptsApi = {
  list: (code: string) => api<Transcript[]>(T(code)),
  get: (code: string, id: number) => api<TranscriptDetail>(`${T(code)}/${id}`),
  check: (code: string, label: string) => api<LayoutCheck>(`${T(code)}/check?label=${enc(label)}`),
  create: (code: string, body: { label: string; title?: string; witness_id?: number | null; taken_on?: string | null }) =>
    api<Transcript>(T(code), { method: "POST", body: JSON.stringify(body) }),
  update: (code: string, id: number, body: { title?: string; witness_id?: number | null; taken_on?: string | null }) =>
    api<Transcript>(`${T(code)}/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
  upload: (code: string, file: File) => {
    const body = new FormData();
    body.append("file", file);
    body.append("request_id", `tr-${crypto.randomUUID()}`);
    return api<{ label: string; version: number; kind: string }>(`${T(code)}/upload`, { method: "POST", body });
  },
  anchor: (code: string, id: number, range: string) =>
    api<{ anchor_id: number; cite: string; from: Ref; to: Ref; wording: string }>(`${T(code)}/${id}/anchor`, {
      method: "POST", body: JSON.stringify({ range }),
    }),
  cites: (code: string, id: number) => api<Cite[]>(`${T(code)}/${id}/cites`),
};

/** Under ["uses", code], so linking or unlinking a passage anywhere refreshes it. */
export const linksKey = (code: string, id?: number) => ["uses", code, "transcript", id];

/** After an excerpt is added, changed or removed: the transcript's own list and the list page's counts. */
export function refreshExcerpts(qc: QueryClient, code: string, id: number) {
  void qc.invalidateQueries({ queryKey: ["excerpts", code, id] });
  void qc.invalidateQueries({ queryKey: ["excerpt-counts", code] });
}

export const excerptsApi = {
  counts: (code: string) => api<ExcerptCounts>(`${X(code)}/counts`),
  links: (code: string, id: number) => api<LineLink[]>(`${X(code)}/${id}/links`),
  list: (code: string, id: number) => api<Excerpt[]>(`${X(code)}/${id}/excerpts`),
  create: (code: string, id: number, body: { range: string; side?: string; note?: string; issues?: string[] }) =>
    api<Excerpt>(`${X(code)}/${id}/excerpts`, { method: "POST", body: JSON.stringify(body) }),
  update: (code: string, excerptId: number, body: { range?: string; side?: string; note?: string; issues?: string[] }) =>
    api<Excerpt>(`${X(code)}/excerpts/${excerptId}`, { method: "PATCH", body: JSON.stringify(body) }),
  remove: (code: string, excerptId: number) => apiDelete(`${X(code)}/excerpts/${excerptId}`),
  importCsv: (code: string, id: number, file: File, side: "ours" | "theirs") => {
    const body = new FormData();
    body.append("file", file);
    body.append("side", side);
    return api<{ imported: number; problems: { row: number; detail: string }[] }>(
      `${X(code)}/${id}/excerpts/import`, { method: "POST", body },
    );
  },
  csvUrl: (code: string, id: number) => apiUrl(`${X(code)}/${id}/excerpts.csv`),
  pdfUrl: (code: string, id: number) => apiUrl(`${X(code)}/${id}/marked.pdf`),
  exhibits: (code: string, id: number) => api<Exhibit[]>(`${X(code)}/${id}/exhibits`),
};
