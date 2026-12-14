// Reader model for non-PDF sources (server/extraction/api.py `reader`).

import { api, type RunSummary } from "@caseorg/api-client/api";

export interface CsvOptions {
  encoding: "auto" | "utf-8" | "utf-16" | "cp949" | "cp1252";
  delimiter: "auto" | "," | ";" | "\t" | "|";
  quoting?: "double" | "single" | "none";
}

export type SheetPin = { anchor: number } | { row: number };
export type HiddenGroup = "rows" | "columns" | "sheets" | "very_hidden";
export type WorkbookCounts = Record<HiddenGroup, number>;

export interface CellNote {
  hidden?: boolean;
  merged?: string;
  error?: boolean;
  cached?: string;
  cache_state?: "missing" | "unverified" | "error";
}

export interface SectionBlock {
  id: number;
  key: string;
  type: string;
  text: string;
  heading_path: string[];
  cells?: [number, number][];
  cell_notes?: Record<string, CellNote>;
  line_start: number | null;
  line_end: number | null;
  page_hint: number | null;
  origin: "embedded" | "ocr";
}

export interface ReaderModel {
  /** An earlier generation pinned by an existing link. */
  historical?: boolean;
  label: string;
  version: number;
  kind: string;
  kind_help: string;
  original_name: string;
  media_type: string;
  sha256: string;
  latest_run: RunSummary | null;
  run: {
    id: number;
    generation: number;
    status: string;
    profile: string;
    page_count: number | null;
    workbook_counts?: WorkbookCounts | null;
    details: Record<string, unknown> & {
      tracked_changes?: { deleted_runs: number; inserted_runs: number; hidden_runs: number; rendered_as_markup: boolean } | null;
      rendering?: Record<string, unknown>;
      encoding?: string;
      delimiter?: CsvOptions["delimiter"];
      csv_options?: CsvOptions;
      epoch?: string;
      included_hidden?: HiddenGroup[];
      line_endings?: string;
    };
    tool_versions: Record<string, string>;
  } | null;
  rendition: {
    id: number;
    kind: string;
    kind_label: string;
    pipeline: string;
    options: Record<string, unknown>;
    sha256: string;
    size: number;
  } | null;
  blocks: SectionBlock[];
  /** True when the shown generation is READY (anchors can be created). */
  citable: boolean;
  source?: { text: string; truncated: boolean; encoding: string; line_endings: string; lines: number };
  preview?: { available: boolean; url: string | null; omitted: Record<string, number>; csp: string };
  image?: {
    display_size: [number, number];
    stored_size: [number, number];
    dpi: number;
    dpi_assumed: boolean;
    exif_transposed: boolean;
    frames: number;
  } | null;
}

type ReaderPin = SheetPin | { reading: number };

export function readerModel(code: string, label: string, v: number, pin?: ReaderPin) {
  const suffix = !pin ? "" : "reading" in pin ? `?reading=${pin.reading}` : "anchor" in pin ? `?anchor=${pin.anchor}` : `?row=${pin.row}`;
  return api<ReaderModel>(`proceedings/${code}/evidence/${encodeURIComponent(label)}/versions/${v}/reader${suffix}`);
}

/** The main reader and the embedded viewer must share the same pinned generation. */
export function readerQuery(code: string, label: string, v: number, kind?: string, anchor?: number, row?: number, reading?: number) {
  const sheet = kind === "xlsx" || kind === "csv";
  const pin: ReaderPin | undefined = reading ? { reading } : !sheet ? undefined : anchor ? { anchor } : row ? { row } : undefined;
  return {
    queryKey: pin ? ["reader", code, label, v, pin] : ["reader", code, label, v],
    queryFn: () => readerModel(code, label, v, pin),
  };
}

/** A passage chosen in a section or OCR-text pane, ready to become an anchor. */
export interface SectionPending {
  /** Cache key so repeated actions reuse one anchor. */
  key: string;
  preview: string;
  body: Record<string, unknown>;
}
