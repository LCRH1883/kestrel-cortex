import { api } from "@caseorg/api-client/http";
import { investigationUrl } from "./data";

export type ImportKind = "browser" | "dataset" | "wacz";
export const datasetsPath = (id: number) => `investigations/${id}/datasets`;
export const datasetsKey = (id: number) => ["investigations", id, "datasets"] as const;
export const datasetsUrl = (id: number) => `${investigationUrl(id, "evidence")}?view=datasets`;

export interface CapturePreview {
  title: string; url: string; captured_at: string; has_screenshot: boolean;
  limitations: string[]; sha256: string; size: number; excerpt: string;
}
export interface CaptureDetail extends CapturePreview { html_url: string; replay_url: string; screenshot_url: string | null }
export interface ArchivePage { number: number; title: string; url: string; address_key: string; captured_at: string; inferred: boolean }
export interface ArchiveManifest {
  title: string; sha256: string; size: number; version: string; pages: ArchivePage[]; page_count: number; response_count: number;
  inferred_page_count: number; omitted_page_count: number;
}
export interface CsvPreview { columns: string[]; rows: { number: number; values: string[] }[]; row_count: number; sha256: string }
export interface Dataset {
  id: number; original_id: number; title: string; edition: string; filename: string; version: number;
  columns: string[]; mapping: { label: number; identifier: number | null; date: number | null }; row_count: number;
}
export interface DatasetRow { number: number; values: string[]; label: string; identifier: string | null; date: string | null }
export interface DatasetPage { dataset: Dataset; rows: DatasetRow[]; total: number; page_size: number; page: number }
export type ReviewedFile = { kind: "browser"; file: File; preview: CapturePreview } | { kind: "dataset"; file: File; preview: CsvPreview }
  | { kind: "wacz"; file: File; preview: ArchiveManifest };

export const importPath = (id: number, kind: ImportKind) =>
  `investigations/${id}/${{ browser: "browser-captures", dataset: "datasets", wacz: "wacz" }[kind]}`;
export async function previewFile(id: number, kind: ImportKind, file: File): Promise<ReviewedFile> {
  const max = kind === "dataset" ? 8 : 32;
  if (file.size > max * 1024 * 1024) throw new Error(`Choose a file of ${max} MiB or smaller.`);
  const form = new FormData();
  form.set("file", file);
  const path = `${importPath(id, kind)}/preview`;
  const options = { method: "POST", body: form };
  switch (kind) {
    case "browser": return { kind, file, preview: await api<CapturePreview>(path, options) };
    case "wacz": return { kind, file, preview: await api<ArchiveManifest>(path, options) };
    case "dataset": return { kind, file, preview: await api<CsvPreview>(path, options) };
  }
}
