import { api, apiDelete } from "@caseorg/api-client/api";
import type { ThingKind } from "./thingWords";

export type Involvement = "where_it_happened" | "about" | "moved_from" | "moved_to" | "mentioned";

export interface Thing {
  id: number;
  kind: ThingKind;
  kind_label: string;
  name: string;
  short_name: string;
  aliases: string[];
  address: string;
  notes: string;
  event_count: number;
  /** How many other cases have this record. */
  other_cases: number;
}

export interface Option<T extends string = string> {
  value: T;
  label: string;
}

export interface ThingList {
  things: Thing[];
  kinds: Option<ThingKind>[];
  involvements: Option<Involvement>[];
}

export interface ThingEvent {
  id: number;
  description: string;
  date_label: string;
  dated: boolean;
  involvement: { id: number; involvement: Involvement; involvement_label: string; note: string }[];
  source: { label: string; version: number; where: string; anchor_id: number } | null;
}

export interface ThingDocument {
  label: string;
  title: string;
  url: string;
  page: number | null;
  excerpt: string;
  mentions: number;
  names: string[];
  event_sources: number;
}

export interface ThingProfile {
  thing: Thing;
  events: ThingEvent[];
  documents: ThingDocument[];
  /** Always empty: the Testimony tab reads transcripts/mentions (it depends on who is reading). */
  testimony: unknown[];
}

export interface EventThingLink {
  id: number;
  involvement: Involvement;
  involvement_label: string;
  note: string;
  thing: { id: number; name: string; kind: ThingKind };
}

export interface MergeResult {
  id: number | null;
  moved: { model: string; what: string; count: number }[];
  left: { model: string; what: string; count: number; why: string }[];
  aliases_added: string[];
  dry_run: boolean;
}

export interface MergeRecord {
  id: number;
  kind: "merge" | "undo";
  kind_label: string;
  at: string;
  kept: { id: number; name: string };
  merged: { id: number; name: string };
  aliases_added: string[];
  undone: boolean;
}

export type ThingInput = Partial<Pick<Thing, "kind" | "name" | "short_name" | "aliases" | "address" | "notes">>;

const base = (code: string) => `proceedings/${encodeURIComponent(code)}`;
const json = (method: string, body: unknown): RequestInit => ({ method, body: JSON.stringify(body) });

export const thingsApi = {
  list: (code: string) => api<ThingList>(`${base(code)}/things`),
  profile: (code: string, id: number) => api<ThingProfile>(`${base(code)}/things/${id}`),
  create: (code: string, data: ThingInput) => api<Thing>(`${base(code)}/things`, json("POST", data)),
  update: (code: string, id: number, data: ThingInput) =>
    api<Thing>(`${base(code)}/things/${id}`, json("PATCH", data)),
  remove: (code: string, id: number) => apiDelete(`${base(code)}/things/${id}`),
  merge: (code: string, id: number, into: number, dryRun = false) =>
    api<MergeResult>(`${base(code)}/things/${id}/merge`, json("POST", { into, dry_run: dryRun })),
  merges: (code: string, id: number) => api<MergeRecord[]>(`${base(code)}/things/${id}/merges`),
  undoMerge: (code: string, mergeId: number) =>
    api<unknown>(`${base(code)}/thing-merges/${mergeId}/undo`, { method: "POST" }),
  eventThings: (code: string, eventId: number) =>
    api<{ links: EventThingLink[] }>(`${base(code)}/events/${eventId}/things`),
  link: (code: string, eventId: number, thingId: number, involvement: Involvement) =>
    api<{ links: EventThingLink[] }>(
      `${base(code)}/events/${eventId}/things`,
      json("POST", { thing_id: thingId, involvement }),
    ),
  unlink: (code: string, linkId: number) => apiDelete(`${base(code)}/event-things/${linkId}`),
};
