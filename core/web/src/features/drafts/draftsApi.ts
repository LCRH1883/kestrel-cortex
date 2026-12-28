// Client for server/drafts/api.py. Saves use a raw fetch so a 409 body (head/saved revision) is readable.
import { api, ApiError, apiUrl, csrfHeader } from "@caseorg/api-client/api";
import type { CitationCheck, CitationFix } from "./cite/citationWords";
import type { NoteLink } from "../notes/notesApi";

export type LinkStatus = "source-linked" | "source-linked, edited" | "source-linked, not used" | "source unavailable";

export interface SourceLink {
  id: number;
  position: number;
  status: LinkStatus;
  available: boolean;
  label?: string;
  title?: string;
  version?: number;
  /** A later version of the file opens in this case; the link stays on the one cited. */
  newer_version?: number | null;
  page_start?: number | null;
  page_end?: number | null;
  page_label?: string;
  origin?: string;
  section_ref?: string;
  original_quote?: string;
  anchor_id?: number | null;
  open_url?: string;
}

export interface FrozenPdf {
  sha256: string;
  page_count: number;
  created_at: string;
  converter: string;
  source_sha256: string;
}

/** A PDF is made without fetching anything the Word file only links to. */
export const linkedPictureWords = (n: number) =>
  n === 1 ? "1 linked picture does not show in a PDF made here." : `${n} linked pictures do not show in a PDF made here.`;

export interface RevisionSummary {
  number: number;
  parent: number | null;
  title: string;
  created_at: string;
  created_by: string | null;
  size: number;
  sha256: string;
  media_type?: string;
  is_head: boolean;
  conflict_of: number | null;
  frozen_pdf?: FrozenPdf | null;
}

export type Destination = "ui" | "local_ai" | "hosted_ai" | "export_private" | "export_shared";

export interface BlockedSource {
  label: string | null;
  display: string;
  version?: number;
  reason?: string;
  reason_label?: string;
}

/** drafts.policy decision for one destination; labels only where the user may still see them. */
export interface UseDecision {
  destination: Destination;
  destination_label: string;
  allowed: boolean;
  sources_allowed: boolean;
  blocked_sources: BlockedSource[];
  can_approve: boolean;
  flags: string[];
  approval?: { id: number; reason: string; at: string; by: string | null; revision: number };
}

export type DraftOrigin = "blank" | "from_source" | "copy" | "converted" | "clean_copy" | "imported" | "built";

export interface DraftDetail {
  id: number;
  proceeding: string;
  title: string;
  kind: "note" | "draft";
  format: "markdown" | "docx";
  origin: DraftOrigin;
  privacy: "private";
  created_at: string;
  updated_at: string;
  /** Set while archived: hidden from the notes list; its revisions are kept. */
  archived_at: string | null;
  url: string;
  head_revision: number | null;
  revision: RevisionSummary;
  /** Markdown text, or the text read from the Word file; masked when a source is not permitted here. */
  content: string;
  masked: boolean;
  read_only: boolean;
  restriction: UseDecision;
  uses: Partial<Record<Destination, UseDecision>>;
  links: SourceLink[];
  conflicts: RevisionSummary[];
  derived_from: { document: number; revision: number; title: string; url: string } | null;
  derivation: Record<string, string | number>;
  /** Word drafts only (absent while restricted). */
  file_url?: string;
  review?: {
    tracked_insertions: number; tracked_deletions: number; tracked_moves: number; tracked_formatting: number;
    comments: number; tables: number; sections: number;
    /** What the file holds that the browser editor keeps but cannot show, in plain words ("2 form fields"). */
    not_shown: string[];
    /** What editing its line in the browser editor would alter ("1 footnote with its own mark"). */
    may_change: string[];
    /** Pictures the file only links to; a PDF made here does not show them. */
    linked_pictures: number;
  } | null;
  replayed?: boolean;
}

export interface DraftRow {
  id: number;
  title: string;
  kind: "note" | "draft";
  format: "markdown" | "docx";
  origin: DraftOrigin;
  privacy: "private";
  created_at: string;
  updated_at: string;
  archived_at: string | null;
  head_revision: number | null;
  link_count: number;
  url: string;
  restricted: boolean;
  approved_use: boolean;
}

export type BlockTargetKind = "claim" | "evidence" | "correspondence" | "authority" | "chronology";

export interface NoteBlockLink {
  id: number;
  document_id: number;
  document_title: string;
  document_url: string;
  block_excerpt: string;
  target_kind: BlockTargetKind;
  target_ref: string;
  target_label: string;
  target_url: string;
  created_by: string | null;
  created_at: string;
}

export interface CreateBlockLinkBody {
  block_excerpt: string;
  target_kind: BlockTargetKind;
  target_ref: string;
  target_label: string;
  target_url: string;
}

export interface FromSourceBody {
  anchor_ids?: number[];
  sources?: { label: string; version: number; pages?: number[]; whole?: boolean }[];
  format: "markdown" | "docx";
  title?: string;
  include_headings?: boolean;
}

/** A file of the case at a page, or a passage of it. */
export type ChosenSource = { label: string; version: number; page?: number } | { anchor_id: number };

export interface CitationFixBody {
  revision: number;
  key: string;
  action: CitationFix;
  source?: ChosenSource;
  idempotency_key: string;
}

export interface ConflictBody {
  detail: string;
  head_revision: number;
  saved_revision: number;
  replayed: boolean;
}

export type SaveOutcome =
  | { kind: "saved"; draft: DraftDetail }
  | { kind: "conflict"; conflict: ConflictBody };

/** One case in a draft's table of authorities (drafts/<id>/authorities). */
export interface ToaCase {
  authority_id: number;
  citation_markdown: string;
  citation_text: string;
  pinpoints: string[];
  cited_count: number;
  url: string;
  warnings: string[];
}

/** One instrument in a draft's table of authorities, with the sections cited. */
export interface ToaLegislation {
  instrument_id: number;
  citation_markdown: string;
  citation_text: string;
  sections: string[];
  cited_count: number;
  url: string;
  warnings: string[];
}

export interface DraftAuthorities {
  cases: ToaCase[];
  legislation: ToaLegislation[];
  /** Links that look like citations but do not resolve in this proceeding. */
  unresolved: { href: string; text: string }[];
}

const base = (code: string) => `proceedings/${encodeURIComponent(code)}/drafts`;

export const draftsApi = {
  list: (code: string) => api<DraftRow[]>(base(code)),
  /** Archived notes only (the plain list hides them). */
  listArchived: (code: string) => api<DraftRow[]>(`${base(code)}?archived=1`),
  setArchived: (code: string, id: number, archived: boolean) =>
    api<DraftDetail>(`${base(code)}/${id}/${archived ? "archive" : "restore"}`, { method: "POST" }),
  get: (code: string, id: number) => api<DraftDetail>(`${base(code)}/${id}`),
  revisions: (code: string, id: number) => api<RevisionSummary[]>(`${base(code)}/${id}/revisions`),
  revision: (code: string, id: number, n: number) => api<DraftDetail>(`${base(code)}/${id}/revisions/${n}`),
  downloadUrl: (code: string, id: number, n: number, destination: "export_private" | "export_shared" = "export_private") =>
    apiUrl(`${base(code)}/${id}/revisions/${n}/download` + (destination === "export_shared" ? "?destination=export_shared" : "")),
  pdfUrl: (code: string, id: number, n: number) => apiUrl(`${base(code)}/${id}/revisions/${n}/pdf`),
  exportPdfUrl: (code: string, id: number) => apiUrl(`${base(code)}/${id}/export-pdf`),
  blockLinks: (code: string, id: number) => api<NoteBlockLink[]>(`${base(code)}/${id}/block-links`),
  createBlockLink: (code: string, id: number, body: CreateBlockLinkBody) =>
    api<NoteBlockLink>(`${base(code)}/${id}/block-links`, { method: "POST", body: JSON.stringify(body) }),
  deleteBlockLink: (code: string, id: number, linkId: number) =>
    api<void>(`${base(code)}/${id}/block-links/${linkId}`, { method: "DELETE" }),
  createTask: (code: string, body: { title: string; draft_id?: number }) =>
    api<{ id: number; title: string }>(`proceedings/${encodeURIComponent(code)}/tasks`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  createBlank: (code: string, title: string, format: "markdown" | "docx" = "markdown") =>
    api<DraftDetail>(base(code), { method: "POST", body: JSON.stringify({ title, format }) }),
  importDocx: (code: string, file: File, title?: string) => {
    const form = new FormData();
    form.set("format", "docx");
    form.set("file", file, file.name);
    if (title) form.set("title", title);
    return api<DraftDetail>(base(code), { method: "POST", body: form });
  },
  fromSource: (code: string, body: FromSourceBody) =>
    api<DraftDetail>(`${base(code)}/from-source`, { method: "POST", body: JSON.stringify(body) }),
  convertToWord: (code: string, id: number, n: number) =>
    api<DraftDetail>(`${base(code)}/${id}/revisions/${n}/convert`, { method: "POST", body: JSON.stringify({}) }),
  cleanCopy: (code: string, id: number, n: number, comments: "keep" | "remove") =>
    api<DraftDetail>(`${base(code)}/${id}/revisions/${n}/clean-copy`, {
      method: "POST",
      body: JSON.stringify({ comments, accept_all_changes: true }),
    }),
  freezePdf: (code: string, id: number, n: number) =>
    api<RevisionSummary & { created: boolean; linked_pictures: number }>(`${base(code)}/${id}/revisions/${n}/pdf`, { method: "POST" }),
  approve: (code: string, id: number, destination: Destination, reason: string) =>
    api<UseDecision>(`${base(code)}/${id}/approvals`, {
      method: "POST",
      body: JSON.stringify({ destination, reason, action: "approve" }),
    }),
  authorities: (code: string, id: number) => api<DraftAuthorities>(`${base(code)}/${id}/authorities`),
  /** Every place in the saved draft that names a source, and what the app found there. */
  citations: (code: string, id: number) => api<CitationCheck>(`${base(code)}/${id}/citations`),
  /** Saves one fix as a new revision (a tracked change in Word); 409 when the draft moved on since it was checked. */
  fixCitation: (code: string, id: number, body: CitationFixBody) =>
    api<DraftDetail>(`${base(code)}/${id}/citations/fix`, { method: "POST", body: JSON.stringify(body) }),
  /** Markdown drafts only: saves a new revision with the table added; 409 when the draft moved on. */
  insertAuthorities: (
    code: string,
    id: number,
    body: { position: "end" | "start"; heading?: string; parent_revision?: number; idempotency_key?: string },
  ) => api<DraftDetail>(`${base(code)}/${id}/authorities/insert`, { method: "POST", body: JSON.stringify(body) }),
  copyRevision: (code: string, id: number, n: number, title?: string) =>
    api<DraftDetail>(`${base(code)}/${id}/revisions/${n}/copy`, {
      method: "POST",
      body: JSON.stringify(title ? { title } : {}),
    }),

  /** Resolves only after the server acknowledged a persisted revision (200) or a kept conflict branch (409). */
  async save(
    code: string,
    id: number,
    body: { content: string; parent_revision: number; idempotency_key: string; title?: string },
  ): Promise<SaveOutcome> {
    const res = await fetch(apiUrl(`${base(code)}/${id}/content`), {
      method: "PUT",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json", Accept: "application/json", "X-CSRFToken": csrfHeader() },
      body: JSON.stringify(body),
    });
    let json: unknown = null;
    try {
      json = await res.json();
    } catch {
      /* non-JSON body (proxy error page) */
    }
    if (res.status === 200 && json) return { kind: "saved", draft: json as DraftDetail };
    if (res.status === 409 && json) return { kind: "conflict", conflict: json as ConflictBody };
    const detail = (json as { detail?: string } | null)?.detail ?? res.statusText ?? "Save failed";
    throw new ApiError(res.status, detail);
  },
};

export function newKey(): string {
  const c = globalThis.crypto;
  if (c?.randomUUID) return c.randomUUID().replace(/-/g, "");
  return `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 12)}`;
}

/** Word save: the exported DOCX bytes as multipart. Same outcomes as `save`. */
export async function saveDocx(
  code: string,
  id: number,
  body: { file: Blob; parent_revision: number; idempotency_key: string; title?: string },
): Promise<SaveOutcome> {
  const form = new FormData();
  form.set("file", body.file, "draft.docx");
  form.set("parent_revision", String(body.parent_revision));
  form.set("idempotency_key", body.idempotency_key);
  if (body.title !== undefined) form.set("title", body.title);
  const res = await fetch(apiUrl(`${base(code)}/${id}/content`), {
    method: "PUT",
    credentials: "same-origin",
    headers: { Accept: "application/json", "X-CSRFToken": csrfHeader() },
    body: form,
  });
  let json: unknown = null;
  try {
    json = await res.json();
  } catch {
    /* non-JSON body */
  }
  if (res.status === 200 && json) return { kind: "saved", draft: json as DraftDetail };
  if (res.status === 409 && json) return { kind: "conflict", conflict: json as ConflictBody };
  const detail = (json as { detail?: string } | null)?.detail ?? res.statusText ?? "Save failed";
  throw new ApiError(res.status, detail);
}

// ---- Unsaved Word exports kept in this browser (IndexedDB) until acknowledged ----

export interface LocalDocx {
  owner?: string; // editor that wrote this record, absent on older copies
  blob: Blob;
  title: string;
  base: number;
  at: number;
}

const IDB_NAME = "caseorg-drafts";
const IDB_STORE = "docx";

function idb(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open(IDB_NAME, 1);
    req.onupgradeneeded = () => req.result.createObjectStore(IDB_STORE);
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}

async function idbDo<T>(mode: IDBTransactionMode, fn: (s: IDBObjectStore) => IDBRequest<T>): Promise<T> {
  const db = await idb();
  try {
    return await new Promise<T>((resolve, reject) => {
      const tx = db.transaction(IDB_STORE, mode);
      const req = fn(tx.objectStore(IDB_STORE));
      tx.oncomplete = () => resolve(req.result);
      tx.onerror = () => reject(tx.error);
      tx.onabort = () => reject(tx.error);
    });
  } finally {
    db.close();
  }
}

export async function readLocalDocx(code: string, id: number): Promise<LocalDocx | null> {
  try {
    const v = (await idbDo("readonly", (s) => s.get(localKey(code, id)))) as LocalDocx | undefined;
    return v && v.blob instanceof Blob && typeof v.base === "number" ? v : null;
  } catch {
    return null;
  }
}

export async function writeLocalDocx(code: string, id: number, copy: LocalDocx): Promise<boolean> {
  try {
    await idbDo("readwrite", (s) => s.put(copy, localKey(code, id)));
    return true;
  } catch {
    return false; // storage blocked: the editor still holds the changes in memory
  }
}

export async function clearLocalDocx(code: string, id: number, owner: string | undefined): Promise<void> {
  try {
    // A previous editor can finish saving after this draft was reopened. Compare and delete atomically.
    await idbDo("readwrite", (store) => {
      const key = localKey(code, id);
      const request = store.get(key);
      request.onsuccess = () => {
        if (request.result?.owner === owner) store.delete(key);
      };
      return request;
    });
  } catch {
    /* storage unavailable */
  }
}

// ---- Unsaved text kept in this browser until the server acknowledges it ----

export interface LocalCopy {
  owner?: string;
  text: string;
  title: string;
  base: number; // revision the text was edited from
  at: number; // ms timestamp
  /** A note not on the server yet: what it is linked to, its date, and the key that stops it being made twice. */
  note?: { key: string; links: NoteLink[]; noted_at: string | null };
}

const localKey = (code: string, id: number) => `caseorg:draft:${code}:${id}`;

export function readLocal(code: string, id: number): LocalCopy | null {
  try {
    const raw = localStorage.getItem(localKey(code, id));
    if (!raw) return null;
    const parsed = JSON.parse(raw) as LocalCopy;
    return typeof parsed?.text === "string" && typeof parsed.base === "number" ? parsed : null;
  } catch {
    return null;
  }
}

export function writeLocal(code: string, id: number, copy: LocalCopy): boolean {
  try {
    localStorage.setItem(localKey(code, id), JSON.stringify(copy));
    return true;
  } catch {
    return false; // storage full or blocked: the in-memory text is still kept
  }
}

export function clearLocal(code: string, id: number, owner: string | undefined) {
  try {
    if (readLocal(code, id)?.owner === owner) localStorage.removeItem(localKey(code, id));
  } catch {
    /* storage unavailable */
  }
}
