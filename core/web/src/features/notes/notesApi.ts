// Client for the case notes API (modules/legal caseorg_legal/notes). A note's text is saved through draftsApi.
import { api } from "@caseorg/api-client/api";
import type { DraftDetail } from "../drafts/draftsApi";

export interface NoteLink {
  /** Address of the linked record, e.g. "claim:A2". */
  key: string;
  group: string;
  title: string;
  reference?: string;
  url: string;
  /** Made by the user (can be taken off); otherwise it comes from a passage quoted in the note. */
  manual?: boolean;
}

export interface NoteRow {
  id: number;
  title: string;
  snippet: string;
  noted_at: string | null;
  created_at: string;
  updated_at: string;
  archived_at: string | null;
  created_by: string;
  revision: number;
  restricted: boolean;
  url: string;
  links: NoteLink[];
}

export interface NewNote {
  title: string;
  content: string;
  links: string[];
  noted_at: string | null;
  idempotency_key: string;
}

const base = (code: string) => `proceedings/${encodeURIComponent(code)}/notes`;
const send = (method: string, body?: unknown) => ({ method, body: body === undefined ? undefined : JSON.stringify(body) });

export const notesKey = (code: string) => ["notes", code] as const;

export const notesApi = {
  list: (code: string, q = "") => api<{ notes: NoteRow[]; earlier_text: boolean }>(`${base(code)}?${new URLSearchParams({ q })}`),
  one: (code: string, id: number) => api<NoteRow>(`${base(code)}/${id}`),
  create: (code: string, body: NewNote) => api<DraftDetail & { not_linked: string[] }>(base(code), send("POST", body)),
  setDate: (code: string, id: number, noted_at: string | null) => api<NoteRow>(`${base(code)}/${id}`, send("PATCH", { noted_at })),
  link: (code: string, id: number, target: string) => api<NoteRow>(`${base(code)}/${id}/links`, send("POST", { target })),
  unlink: (code: string, id: number, target: string) => api<NoteRow>(`${base(code)}/${id}/links`, send("DELETE", { target })),
  /** The record at an address, or shown by an app path, and the notes linked to it. */
  about: (code: string, at: { source: string } | { path: string }) =>
    api<{ record: NoteLink | null; notes: NoteRow[] }>(`${base(code)}/about?${new URLSearchParams(at as Record<string, string>)}`),
  targets: (code: string, kind: string, q: string) =>
    api<{ kinds: Record<string, string>; options: NoteLink[] }>(`${base(code)}/targets?${new URLSearchParams({ kind, q })}`),
  carryOver: (code: string) => api<{ id: number | null }>(`${base(code)}/carry-over`, send("POST")),
};
