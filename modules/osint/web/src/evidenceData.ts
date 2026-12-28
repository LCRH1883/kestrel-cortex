import { api, apiUrl } from "@caseorg/api-client/http";
import { investigationUrl } from "./data";

export interface Original {
  kind: "file" | "browser" | "dataset" | "wacz";
  id: number;
  title: string;
  filename: string;
  sha256: string;
  size: number;
  url: string;
  publisher: string;
  limitations: string;
  created_at: string;
  captured_at: string;
  published_at: string | null;
  observed_at: string | null;
  collector: string;
  previous: number | null;
  source_reference: number | null;
  version: number;
  report_allowed: boolean;
  text_status: "ready" | "partial" | "unavailable";
  page_count: number;
  reading_note: string;
  attached_to: number | null;
  origin_note: string;
}

export interface Region {
  x: number; y: number; width: number; height: number;
  page_width: number; page_height: number; page_count: number;
  sha256: string; preview_sha256: string; byte_count: number;
}

export interface Anchor {
  id: number;
  acquisition: number;
  kind: "text" | "file" | "csv" | "wacz" | "region" | "media";
  region?: Region | null;
  csv_record?: number | null;
  csv_column?: number | null;
  page: number | null;
  /** Characters in a page of text, or milliseconds in a recording. */
  start: number | null;
  end: number | null;
  quote: string;
  locator: string;
}

export const originalsPath = (id: number) => `investigations/${id}/originals`;
export const isWebArchive = (file: Original) => file.kind === "wacz" || (file.kind === "file" && /\.wacz$/i.test(file.filename));
const RECORDED_SOUND = /\.(mp3|m4a|aac|wav|flac|og[ga]|opus|aiff?|caf|amr|wma)$/i;
const RECORDED_VIDEO = /\.(mp4|m4v|mov|webm|ogv|3gp|mkv|avi|wmv)$/i;
export const isSound = (file: Original) => file.kind === "file" && RECORDED_SOUND.test(file.filename);
export const isRecording = (file: Original) => isSound(file) || (file.kind === "file" && RECORDED_VIDEO.test(file.filename));
/** The server's own limit for a file with this name. */
export const uploadLimit = (name: string) => (RECORDED_SOUND.test(name) || RECORDED_VIDEO.test(name) ? 1024 : 32) * 1024 * 1024;
export const originalsKey = (id: number) => ["investigations", id, "originals"] as const;
export function readingSuffix(page?: number | null, visual?: number | null, line?: number | null) {
  if (page) return "&page=" + page;
  if (visual) return "&visual=" + visual;
  return line ? "&line=" + line : "";
}
export const originalUrl = (id: number, original: number, anchor?: number) =>
  `${investigationUrl(id, "evidence")}?original=${original}${anchor ? `&anchor=${anchor}` : ""}`;
export const downloadOriginal = (id: number, original: number) => apiUrl(`${originalsPath(id)}/${original}/file`);
export const loadOriginals = async (id: number, signal?: AbortSignal) =>
  (await api<{ originals: Original[] }>(originalsPath(id), { signal })).originals;
export const loadAnchors = async (id: number, original: number, signal?: AbortSignal) =>
  (await api<{ anchors: Anchor[] }>(`${originalsPath(id)}/${original}/anchors`, { signal })).anchors;

export function fileSize(size: number) {
  if (size < 1024) return `${size} B`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KiB`;
  return `${(size / (1024 * 1024)).toFixed(1)} MiB`;
}
