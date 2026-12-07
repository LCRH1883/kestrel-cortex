// Reader model for non-PDF sources (server/extraction/api.py `reader`).

import { api, type RunSummary } from "@caseorg/api-client/api";

export interface SectionBlock {
  id: number;
  key: string;
  type: string;
  text: string;
  heading_path: string[];
  line_start: number | null;
  line_end: number | null;
  page_hint: number | null;
  origin: "embedded" | "ocr";
}

export interface ReaderModel {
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
    details: Record<string, unknown> & {
      tracked_changes?: { deleted_runs: number; inserted_runs: number; hidden_runs: number; rendered_as_markup: boolean } | null;
      rendering?: Record<string, unknown>;
      encoding?: string;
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

export function readerModel(code: string, label: string, v: number) {
  return api<ReaderModel>(`proceedings/${code}/evidence/${encodeURIComponent(label)}/versions/${v}/reader`);
}

/** A passage chosen in a section or OCR-text pane, ready to become an anchor. */
export interface SectionPending {
  /** Cache key so repeated actions reuse one anchor. */
  key: string;
  preview: string;
  body: Record<string, unknown>;
}
