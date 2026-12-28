// Calls for "Prepare presentation": frozen, audience-cleared exports. Endpoints: server/analysis/api_exports.py.
// Shapes: ./types.ts. Scope pickers reuse existing list endpoints (claims, incidents, arguments, saved views) and the
// binder list (server/binders/api.py) for FROZEN editions.

import { api, apiDelete, ApiError } from "@caseorg/api-client/api";
import type { BinderRow } from "../../binders/types";
import type { Audience, ExportCheckResult, ExportDetail, ExportFormat, ExportKind, ExportRequest, ExportSummary } from "./types";
import { formatDateTime } from "@caseorg/ui/time/zoneTime";

const P = (code: string) => `proceedings/${encodeURIComponent(code)}/analysis`;
const enc = encodeURIComponent;

/** Lists come back as a bare array or as `{results}`. */
function rows<T>(data: unknown): T[] {
  if (Array.isArray(data)) return data as T[];
  const r = (data as { results?: T[] } | null)?.results;
  return Array.isArray(r) ? r : [];
}

export const exKeys = {
  list: (code: string) => ["analysis-exports", code, "list"] as const,
  detail: (code: string, localId: string) => ["analysis-exports", code, "detail", localId] as const,
  editions: (code: string) => ["analysis-exports", code, "editions"] as const,
  check: (code: string, body: ExportRequest) => ["analysis-exports", code, "check", body] as const,
  picker: (code: string, what: string) => ["analysis-exports", code, "picker", what] as const,
};

export const exApi = {
  list: async (code: string, signal?: AbortSignal) =>
    rows<ExportSummary>(await api<unknown>(`${P(code)}/exports`, { signal, cache: "no-store" })),
  detail: (code: string, localId: string, signal?: AbortSignal) =>
    api<ExportDetail>(`${P(code)}/exports/${enc(localId)}`, { signal, cache: "no-store" }),
  create: (code: string, body: ExportRequest) =>
    api<ExportSummary>(`${P(code)}/exports`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  /** The numbers of the export this body would make now. Stores nothing. */
  check: (code: string, body: ExportRequest, signal?: AbortSignal) =>
    api<ExportCheckResult>(`${P(code)}/exports/check`, { method: "POST", body: JSON.stringify(body), signal, cache: "no-store" }),
  remove: (code: string, localId: string) => apiDelete(`${P(code)}/exports/${enc(localId)}`),
};

/** The exports page with one export selected, keeping the other choices in the current query (kind, scope…). */
export function exportUrl(code: string, localId: string, current?: URLSearchParams) {
  const q = new URLSearchParams(current);
  q.set("sel", localId);
  return `/c/${encodeURIComponent(code)}/analysis/exports?${q}`;
}

export const isActive = (s: { status: ExportSummary["status"] }) => s.status === "queued" || s.status === "building";

// ---------------------------------------------------------------- pickers

export interface PickOption {
  value: string;
  label: string;
}

export interface FrozenEdition {
  id: number;
  label: string; // "Trial record, edition 1"
  frozen_at: string | null;
  leaf_count: number;
}

export const pickApi = {
  editions: async (code: string): Promise<FrozenEdition[]> =>
    (await api<BinderRow[]>(`proceedings/${enc(code)}/binders`)).flatMap((b) =>
      b.editions
        .filter((e) => e.frozen)
        .map((e) => ({
          id: e.id,
          label: `${b.title}, edition ${e.number}`,
          frozen_at: e.frozen_at,
          leaf_count: e.leaf_count,
        })),
    ),
  claims: async (code: string): Promise<PickOption[]> =>
    rows<{ local_id: string; title: string }>(await api<unknown>(`proceedings/${enc(code)}/claims`)).map((c) => ({
      value: c.local_id,
      label: `${c.local_id} · ${c.title}`,
    })),
  incidents: async (code: string): Promise<PickOption[]> =>
    rows<{ local_id: string; label: string }>(await api<unknown>(`${P(code)}/incidents`)).map((i) => ({
      value: i.local_id,
      label: `${i.local_id} · ${i.label}`,
    })),
  arguments: async (code: string): Promise<PickOption[]> =>
    rows<{ id: number; claim: string; title: string }>(await api<unknown>(`proceedings/${enc(code)}/arguments`)).map(
      (a) => ({
        value: String(a.id),
        label: `${a.claim} · ${a.title}`,
      }),
    ),
  views: async (code: string): Promise<PickOption[]> =>
    rows<{ id: number; name: string; kind: string }>(await api<unknown>(`${P(code)}/graph-views`)).map((v) => ({
      value: String(v.id),
      label: `${v.name} (${v.kind === "proof" ? "proof map" : "relationship map"})`,
    })),
};

// ---------------------------------------------------------------- labels and rules

export const KIND_OPTIONS: {
  value: ExportKind;
  label: string;
  hint: string;
  privateOnly?: boolean;
}[] = [
  {
    value: "chronology",
    label: "Chronology",
    hint: "Dated events in order, with the sources for each.",
  },
  {
    value: "matrix",
    label: "Issue matrix",
    hint: "Allegations and their parts, with the sources.",
  },
  {
    value: "relationship",
    label: "Relationship diagrams",
    hint: "Small diagrams with a numbered list.",
  },
  {
    value: "proof",
    label: "Proof outline",
    hint: "Each step of the reasoning and what challenges it.",
  },
  {
    value: "key_events",
    label: "Key events",
    hint: "Top events, with review notes.",
    privateOnly: true,
  },
  {
    value: "worksheet",
    label: "Argument worksheet",
    hint: "Arguments, steps and open gaps.",
    privateOnly: true,
  },
];

export const PRIVATE_ONLY_REASON = "It carries review notes and gaps, which are private work product.";

export const AUDIENCE_OPTIONS: {
  value: Audience;
  label: string;
  hint: string;
}[] = [
  {
    value: "private",
    label: "Private work product",
    hint: "You and your team. Includes your notes, gaps and review prompts.",
  },
  {
    value: "shareable",
    label: "Shareable court edition",
    hint: "The court or other parties. Your private work is left out.",
  },
];

export type ScopeKind = ExportRequest["scope"]["kind"];

export const SCOPE_LABEL: Record<ScopeKind, string> = {
  case: "Whole case",
  claim: "Allegation",
  incident: "Incident",
  argument: "Argument",
  view: "Saved view",
};

/** Scopes offered for each kind; the server re-checks every choice. */
export const SCOPES_FOR: Record<ExportKind, ScopeKind[]> = {
  chronology: ["case", "claim", "incident"],
  matrix: ["case", "claim"],
  relationship: ["case", "claim", "incident", "view"],
  proof: ["claim", "argument", "view"],
  key_events: ["case", "claim"],
  worksheet: ["case", "claim", "argument"],
};

export const ALL_FORMATS: ExportFormat[] = ["pdf", "html", "svg", "json", "zip"];

export const FORMAT_LABEL: Record<ExportFormat, string> = {
  pdf: "PDF",
  html: "Web page (HTML)",
  svg: "Diagrams (SVG)",
  json: "Data (JSON)",
  zip: "Offline pack (ZIP)",
};

export const SVG_UNAVAILABLE_REASON = "Only relationship diagrams and proof outlines have diagrams.";

export function formatsFor(kind: ExportKind): ExportFormat[] {
  return kind === "relationship" || kind === "proof"
    ? ["pdf", "html", "svg", "json", "zip"]
    : ["pdf", "html", "json", "zip"];
}

export const STATUS_MARK: Record<ExportSummary["status"], string> = {
  queued: "m-pending",
  building: "m-running",
  ready: "m-ok",
  failed: "m-err",
};

export function errorText(e: unknown, what: string): string {
  if (e instanceof ApiError) {
    if (e.status === 501) return `The ${what} service is not available yet.`;
    const problems = e.data?.problems;
    if (Array.isArray(problems) && problems.length) {
      return `${e.message} ${problems.map((p) => (p as { message?: string }).message ?? String(p)).join(" ")}`.trim();
    }
    return e.message;
  }
  return e instanceof Error ? e.message : `Could not load the ${what}.`;
}

export function when(iso: string | null | undefined): string {
  return formatDateTime(iso, { fallback: "—" });
}

export function sizeText(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}
