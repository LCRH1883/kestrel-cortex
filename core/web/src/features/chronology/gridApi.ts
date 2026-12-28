// Calls for the chronology grid: saved views, bulk changes, merge, copy (server: chronology/api.py, urls.py).

import { api } from "@caseorg/api-client/api";
import type { ChronEvent } from "./types";
import type { SavedView, ViewDefinition } from "./gridModel";

export type BulkOp = "add_tag" | "remove_tag" | "add_issue" | "remove_issue" | "add_person" | "remove_person" | "archive" | "restore";

export interface BulkStep {
  op: BulkOp;
  ids: number[];
  tag?: string;
  issue?: string;
  person?: number;
  role?: string | null;
}

export interface BulkResult {
  preview: boolean;
  changed: number[];
  unchanged: number[];
  missing: number[];
  locked: { id: number; reason: string }[];
  undo: BulkStep[];
}

export interface MergeResult {
  preview: boolean;
  base: number;
  merging: number[];
  accounts: number;
  people: number;
  issues: number;
  tags: number;
  notes: number;
  undo?: Record<string, unknown>;
}

const post = <T>(path: string, body: unknown) => api<T>(path, { method: "POST", body: JSON.stringify(body) });

export const viewsKey = (code: string) => ["saved-views", "events", code];

export const gridApi = {
  views: (code: string) => api<SavedView[]>(`proceedings/${code}/views/events`),
  createView: (code: string, name: string, definition: ViewDefinition) =>
    post<SavedView>(`proceedings/${code}/views/events`, { name, definition }),
  updateView: (code: string, view: SavedView, patch: { name?: string; definition?: ViewDefinition }) =>
    api<SavedView>(`proceedings/${code}/views/events/${view.id}`, {
      method: "PATCH", body: JSON.stringify({ revision: view.revision, ...patch }),
    }),
  deleteView: (code: string, id: number) => api<void>(`proceedings/${code}/views/events/${id}`, { method: "DELETE" }),
  bulk: (code: string, step: BulkStep, preview = false) => post<BulkResult>(`proceedings/${code}/events/bulk`, { ...step, preview }),
  undo: (code: string, steps: BulkStep[]) => post<{ results: BulkResult[] }>(`proceedings/${code}/events/bulk`, { undo: steps }),
  merge: (code: string, ids: number[], preview = false) => post<MergeResult>(`proceedings/${code}/events/merge`, { ids, preview }),
  undoMerge: (code: string, undo: Record<string, unknown>) => post<unknown>(`proceedings/${code}/events/merge`, { undo }),
  copy: (code: string, id: number) => post<ChronEvent>(`proceedings/${code}/events/${id}/copy`, {}),
  remove: (code: string, id: number) => api<void>(`proceedings/${code}/events/${id}`, { method: "DELETE" }),
  patch: (code: string, id: number, body: Record<string, unknown>) =>
    api<ChronEvent>(`proceedings/${code}/events/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
};

/** "3 events" / "1 event". */
export const eventCount = (n: number) => `${n} event${n === 1 ? "" : "s"}`;

/** What a bulk change did, in plain words. */
export function outcomeText(r: BulkResult, verb: string): string {
  const parts = [r.preview ? `Will ${verb} ${eventCount(r.changed.length)}.` : `Changed ${eventCount(r.changed.length)}.`];
  if (r.unchanged.length) parts.push(`${eventCount(r.unchanged.length)} already as asked.`);
  if (r.locked.length) parts.push(`${eventCount(r.locked.length)} left alone: ${[...new Set(r.locked.map((l) => l.reason))].join("; ")}.`);
  if (r.missing.length) parts.push(`${eventCount(r.missing.length)} not in this case.`);
  return parts.join(" ");
}
