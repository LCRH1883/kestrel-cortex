import { investigationUrl } from "./data";
import type { LinkCitation } from "./entityData";

export const workKinds = { task: "Task", lead: "Lead" };
export const workStatuses = { open: "Open", in_progress: "In progress", waiting: "Waiting", done: "Done", dismissed: "Dismissed" };
export const workPriorities = { high: "High", normal: "Normal", low: "Low" };
export type WorkKind = keyof typeof workKinds;
export type WorkStatus = keyof typeof workStatuses;

export interface WorkItem {
  research_id: number | null; research_revision: number | null;
  id: number; kind: WorkKind; title: string; status: WorkStatus; priority: keyof typeof workPriorities;
  next_step: string; due_on: string | null; follow_up_on: string | null; citation_count: number;
  converted_at: string | null; closed_at: string | null; updated_at: string; created_at: string; revision: number;
}

export interface WorkDetail extends WorkItem { notes: string; citations: LinkCitation[] }
export interface WorkList { items: WorkItem[]; total: number; page: number; page_size: number }

export const workPath = (id: number) => `investigations/${id}/work`;
export const workKey = (id: number) => ["investigations", id, "work"] as const;
export const isClosed = (status: string) => status === "done" || status === "dismissed" || status === "closed";

export function workUrl(id: number, item?: number) {
  const params = new URLSearchParams({ view: "work" });
  if (item) params.set("item", String(item));
  return investigationUrl(id) + "?" + params;
}

export function newWorkUrl(id: number, kind: WorkKind, original?: number, anchor?: number) {
  const params = new URLSearchParams({ view: "work", new: kind });
  if (original) params.set("original", String(original));
  if (anchor) params.set("anchor", String(anchor));
  return investigationUrl(id) + "?" + params;
}

export function workFilters(params: URLSearchParams) {
  const filters = new URLSearchParams();
  for (const field of ["q", "kind", "status", "priority", "due", "original_id", "anchor_id", "research_id", "page"]) {
    const value = params.get(field);
    if (value) filters.set(field, value);
  }
  return filters;
}
