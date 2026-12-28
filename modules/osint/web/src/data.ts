import { api } from "@caseorg/api-client/http";
import type { LinkCitation } from "./entityData";

export interface Session {
  authenticated: boolean;
  username?: string;
  needs_setup?: boolean;
}

export interface Investigation {
  id: number;
  title: string;
  question: string;
  scope: string;
  status: "open" | "closed";
  created_at: string;
}

export interface SourceRecord {
  id: number;
  title: string;
  url: string;
  notes: string;
  created_at: string;
}

export const journalOutcomes = {
  unrecorded: "Not recorded", positive: "Positive", negative: "Negative", inconclusive: "Inconclusive",
};

export interface ResearchSummary extends SourceRecord {
  query: string;
  outcome: keyof typeof journalOutcomes;
  next_step: string;
  revision: number;
  citation_count: number;
}

export interface ResearchEntry extends ResearchSummary {
  citations: LinkCitation[];
}

export function loadResearchEntry(id: number, entry: number, signal?: AbortSignal) {
  return api<ResearchEntry>(`investigations/${id}/research/${entry}`, { signal });
}

export type Register = "research" | "evidence";

export function investigationUrl(id: number, section = "investigation"): string {
  return `/investigations/${id}/${section}`;
}

export function registerKey(id: number, register: Register) {
  return ["investigations", id, register] as const;
}

export async function getRegister(id: number, register: Register, signal?: AbortSignal): Promise<SourceRecord[]> {
  const path = `investigations/${id}/${register}`;
  if (register === "research") return (await api<{ entries: ResearchSummary[] }>(path, { signal })).entries;
  return (await api<{ evidence: SourceRecord[] }>(path, { signal })).evidence;
}

export function safeWebUrl(value: string): string | undefined {
  try {
    const parsed = new URL(value);
    return ["https:", "http:"].includes(parsed.protocol) ? parsed.href : undefined;
  } catch { return undefined; }
}

export function submit<T>(path: string, method: "POST" | "PATCH", values: object) {
  return api<T>(path, { method, body: JSON.stringify(values) });
}

export function displayDate(iso: string): string {
  return new Intl.DateTimeFormat(undefined, { dateStyle: "medium" }).format(new Date(iso));
}
