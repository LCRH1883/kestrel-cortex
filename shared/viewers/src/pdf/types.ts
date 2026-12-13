// Types and calls for anchors, evidence uses and stored page text
// (server/citations, server/arguments, server/documents version_text).

import { api, ApiError, type RunSummary } from "@caseorg/api-client/api";

export type Direction = "supports" | "contradicts" | "context";

export const DIRECTIONS: { value: Direction; label: string; color: string }[] = [
  { value: "supports", label: "Supports", color: "green" },
  { value: "contradicts", label: "Contradicts", color: "volcano" },
  { value: "context", label: "Context", color: "default" },
];

/** Normalized 0..1 page rectangle, top-left origin: [x0, top, x1, bottom]. */
export type Rect = [number, number, number, number];

export interface AnchorSegment {
  block_id: number | null;
  /** Section sources (HTML, Markdown, DOCX sections): stable block key; pages have none. */
  block_key?: string | null;
  /** Null for section anchors. */
  page: number | null;
  start: number | null;
  end: number | null;
  rects: Rect[];
}

export type AnchorLocator =
  | { kind: "pdf_page"; page: number; page_end: number; copy: "reading" | "original" | "fixed"; rendition: number | null }
  | { kind: "image"; page: 1; page_end: 1; copy: "reading" | "original"; rendition: number | null }
  | {
      kind: "section";
      block_key: string | null;
      block_keys: string[];
      block_type: string;
      heading_path: string[];
      lines: [number, number] | null;
      page_hint: number | null;
    };

/** Server re-check of a text anchor against the exact stored block it pinned. */
export interface AnchorAlignment {
  status: "resolved" | "unresolved" | "not_text";
  reason: string;
}

export interface Anchor {
  id: number;
  kind: "text" | "region" | "pages";
  quote: string;
  description: string;
  label: string;
  title: string;
  version: number;
  version_kind?: string;
  /** Null for section anchors (HTML, Markdown). */
  page_start: number;
  page_end: number;
  segments: AnchorSegment[];
  origin: "embedded" | "ocr" | "mixed" | "transcription";
  origin_label: string;
  prefix: string;
  suffix: string;
  locator: AnchorLocator;
  /** e.g. "PDF p. 5", "fixed PDF p. 2", "lines 3–4 (§ Notes)", "image region". */
  locator_label?: string;
  alignment?: AnchorAlignment;
  /** The reading (parse) the anchor's text is from; chat anchors pin one. */
  run?: { id: number; generation: number } | null;
}

export interface EvidenceUse {
  id: number;
  /** Null when the passage is linked to a factual proposition only (analysis workspace). */
  claim: string | null;
  claim_title: string | null;
  proposition?: { id: number; local_id: string; text: string } | null;
  /** The claim's or proposition's local ID, whichever the use is linked to. */
  target: string;
  direction: Direction;
  direction_label: string;
  explanation: string;
  review_status: "draft" | "reviewed";
  quote: string;
  label: string;
  version: number;
  /** Null for section anchors (HTML, Markdown, Word sections). */
  page_start: number | null;
  page_end: number | null;
  /** Human locator from the server, e.g. "PDF p. 5" or "lines 3–4 (§ Site visit)". */
  locator_label?: string;
  anchor_id: number;
  anchor_kind: Anchor["kind"];
  origin: Anchor["origin"];
  segments: AnchorSegment[];
  acquisition_id: number;
  author: string;
  can_delete: boolean;
  created_at: string;
}

/** [start, end, x0, top, x1, bottom]: code-point offsets + normalized box. */
export type Word = [number, number, number, number, number, number];

export interface PageBlock {
  id: number;
  page: number;
  origin: "embedded" | "ocr";
  text: string;
  words: Word[] | null;
  rotation: number;
  /** When true, the stored rectangles measure whole detected lines, not individual words. */
  line_geometry?: boolean;
}

export interface PageText {
  historical?: boolean;
  run: RunSummary | null;
  blocks: PageBlock[];
}

/** A passage chosen on one page, in code-point offsets into the stored text. */
export interface PendingSelection {
  page: number;
  start: number;
  end: number;
  preview: string;
}

const enc = encodeURIComponent;

export function pageText(
  code: string, label: string, v: number, page: number, anchor?: number, init?: Pick<RequestInit, "signal" | "cache">,
  reading?: number,
) {
  const pin = reading ? `&reading=${reading}` : anchor ? `&anchor=${anchor}` : "";
  return api<PageText>(
    `proceedings/${code}/evidence/${enc(label)}/versions/${v}/text?page=${page}&words=1${pin}`,
    init,
  );
}

/** The page, find panel and reader controls must agree on the pinned reading. */
export function pageTextQuery(code: string, label: string, v: number, page: number, anchor?: number, reading?: number) {
  const key = ["pageText", code, label, v, page];
  return {
    queryKey: reading ? [...key, { reading }] : anchor ? [...key, anchor] : key,
    queryFn: ({ signal }: { signal: AbortSignal }) =>
      pageText(code, label, v, page, anchor, reading ? { signal, cache: "no-store" } : { signal }, reading),
  };
}

export function createAnchor(code: string, label: string, v: number, sel: PendingSelection, runId: number) {
  return api<Anchor>(`proceedings/${code}/anchors`, {
    method: "POST",
    body: JSON.stringify({ label, version: v, run_id: runId, page: sel.page, start: sel.start, end: sel.end }),
  });
}

/** Any anchor body the server accepts (see server/citations/api.py AnchorIn). */
export function postAnchor(code: string, body: Record<string, unknown>) {
  return api<Anchor>(`proceedings/${code}/anchors`, { method: "POST", body: JSON.stringify(body) });
}

export function getAnchor(code: string, id: number) {
  return api<Anchor>(`proceedings/${code}/anchors/${id}`);
}

export function sourceUses(code: string, label: string, v?: number) {
  return api<EvidenceUse[]>(`proceedings/${code}/evidence-uses?label=${enc(label)}${v == null ? "" : `&v=${v}`}`);
}

/** Where a use's target lives: the claim worksheet, or the proposition in the evidence matrix. */
export function targetHref(code: string, u: Pick<EvidenceUse, "claim" | "target">): string {
  return u.claim
    ? `/c/${code}/claims/${encodeURIComponent(u.claim)}`
    : `/c/${code}/analysis/matrix?proposition=${encodeURIComponent(u.target)}`;
}

/** Title of a use's target: the claim title, or the proposition text. */
export function targetTitle(u: Pick<EvidenceUse, "claim_title" | "proposition">): string {
  return u.claim_title ?? u.proposition?.text ?? "";
}

export function createUse(
  code: string,
  body: { claim?: string; proposition?: string; anchor_id: number; direction: Direction; explanation: string },
) {
  return api<EvidenceUse>(`proceedings/${code}/evidence-uses`, { method: "POST", body: JSON.stringify(body) });
}

export function deleteUse(code: string, id: number) {
  return api<void>(`proceedings/${code}/evidence-uses/${id}`, { method: "DELETE" });
}

export interface BinderSummary {
  alias: string | null;
  locations: {
    edition?: number;
    volume?: number | string;
    tab?: string;
    leaf?: number;
    binder?: string;
    frozen?: boolean;
  }[];
}

/** W2's binder-locations endpoint; tolerate absence (404) and either list or object payloads. */
export async function binderSummary(
  code: string,
  label: string,
  v: number,
  page: number,
): Promise<BinderSummary | null> {
  try {
    const raw = await api<unknown>(`proceedings/${code}/binder-locations?label=${enc(label)}&v=${v}&page=${page}`);
    const obj = (Array.isArray(raw) ? { placements: raw } : (raw ?? {})) as Record<string, unknown>;
    const rows = (obj.placements ??
      obj.locations ??
      obj.binder_locations ??
      obj.leaves ??
      []) as BinderSummary["locations"];
    const aliases = (obj.aliases ?? []) as (string | { label: string })[];
    const firstAlias = aliases[0];
    const alias =
      (obj.alias as string | undefined) ??
      (typeof firstAlias === "string" ? firstAlias : firstAlias?.label) ??
      (rows[0] as { alias?: string } | undefined)?.alias ??
      null;
    return { alias: alias ?? null, locations: Array.isArray(rows) ? rows : [] };
  } catch (e) {
    if (e instanceof ApiError && (e.status === 404 || e.status === 501)) return null;
    return null;
  }
}

export function readerHref(code: string, label: string, v: number, page?: number | null, anchor?: number) {
  return `/c/${code}/read/${enc(label)}?v=${v}${page ? `&page=${page}` : ""}${anchor ? `&anchor=${anchor}` : ""}`;
}

/** Where a passage is, for people: "PDF p. 5", "lines 3–4 (§ Notes)", "image region". */
export function anchorWhere(a: Anchor) {
  if (a.locator_label) return a.locator_label;
  return a.page_start === a.page_end ? `PDF p. ${a.page_start}` : `PDF pp. ${a.page_start}–${a.page_end}`;
}

export function citationText(a: Anchor, code: string) {
  const origin = a.origin === "ocr" ? ", OCR text" : a.origin === "mixed" ? ", partly OCR" : "";
  const link = `${window.location.origin}${readerHref(code, a.label, a.version, a.page_start, a.id)}`;
  return `“${a.quote || a.description}” (${a.label} v${a.version}, ${anchorWhere(a)}${origin}) ${link}`;
}
