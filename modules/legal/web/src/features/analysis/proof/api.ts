// Reads for the proof and argument map: the proof projection, proof saved views and their positions, and the
// scope lists (allegations, elements, arguments, reasoning steps). Writes to reasoning live in ./mutations.ts;
// this file only writes saved views and positions, which are presentation, never case data.

import { api, type ClaimRow } from "@caseorg/api-client/api";
import { apiDelete, type ArgumentRow } from "../../claims/legalApi";
import type { ElementRow } from "../api";
import type { InferencePayload, ProofResponse } from "./types";

export type ScopeKind = "claim" | "element" | "argument" | "inference";
export type LayoutDirection = "DOWN" | "RIGHT";

/** What the map asks for. `scope.id` is the value the proof endpoint takes: an allegation or step local id
 * ("A12", "I1"), or an element or argument database id. */
export interface ProofRequest {
  scope: { kind: ScopeKind; id: string } | null;
  challenges: boolean;
  depth: number;
  direction: LayoutDirection;
}

/** Saved proof view config (server: graph_views.py, kind=proof). */
export interface ProofViewConfig {
  scope: { kind: ScopeKind; id: string | number };
  challenges: boolean;
  depth: number;
  direction: LayoutDirection;
}

export interface ProofView {
  id: number;
  name: string;
  kind?: "proof" | "relationship";
  config: ProofViewConfig;
  revision: number;
  positions?: Record<string, { x: number; y: number; pinned: boolean }>;
}

export const DEPTH_DEFAULT = 3;
export const DEPTH_MIN = 0;
export const DEPTH_MAX = 6;
const SCOPE_KEYS: ScopeKind[] = ["inference", "element", "argument", "claim"];

/**
 * Scope from the URL. The most specific key wins (inference > element > argument > claim), so `?claim=A12&inference=I1`
 * (as the Matrix links it) shows step I1 while the left panel keeps allegation A12.
 */
export function readRequest(params: URLSearchParams): ProofRequest {
  let scope: ProofRequest["scope"] = null;
  for (const k of SCOPE_KEYS) {
    const v = params.get(k);
    if (v) {
      scope = { kind: k, id: v };
      break;
    }
  }
  const raw = params.get("depth");
  const d = raw === null || raw === "" ? NaN : Number(raw);
  return {
    scope,
    challenges: params.get("challenges") !== "0",
    depth: Number.isInteger(d) && d >= DEPTH_MIN && d <= DEPTH_MAX ? d : DEPTH_DEFAULT,
    direction: params.get("dir") === "right" ? "RIGHT" : "DOWN",
  };
}

/** URL changes that put a saved view's config on the page (scope keys other than its own are cleared, except
 * `claim`, which the left panel keeps as the chosen allegation). */
export function configParams(c: ProofViewConfig): Record<string, string | undefined> {
  const out: Record<string, string | undefined> = { element: undefined, argument: undefined, inference: undefined };
  out[c.scope.kind] = String(c.scope.id);
  out.challenges = c.challenges === false ? "0" : undefined;
  out.depth = typeof c.depth === "number" && c.depth !== DEPTH_DEFAULT ? String(c.depth) : undefined;
  out.dir = c.direction === "RIGHT" ? "right" : undefined;
  return out;
}

export function requestConfig(req: ProofRequest): ProofViewConfig | null {
  if (!req.scope) return null;
  const numeric = req.scope.kind === "element" || req.scope.kind === "argument";
  return {
    scope: { kind: req.scope.kind, id: numeric ? Number(req.scope.id) : req.scope.id },
    challenges: req.challenges,
    depth: req.depth,
    direction: req.direction,
  };
}

/** Query string for GET analysis/proof. */
export function proofSearch(req: ProofRequest, view?: number): string {
  const q = new URLSearchParams();
  if (req.scope) q.set(req.scope.kind, req.scope.id);
  q.set("challenges", req.challenges ? "1" : "0");
  q.set("depth", String(req.depth));
  if (view) q.set("view", String(view));
  return q.toString();
}

/** Lists may come back bare or wrapped ({results: […]}). */
function rows<T>(data: T[] | { results: T[] } | null | undefined): T[] {
  return Array.isArray(data) ? data : (data?.results ?? []);
}

const json = (method: string, body: unknown): RequestInit => ({ method, body: JSON.stringify(body) });
const enc = encodeURIComponent;

export const proofKeys = {
  all: (code: string) => ["proof", code] as const,
  proof: (code: string, search: string) => ["proof", code, search] as const,
  views: (code: string) => ["proof-views", code] as const,
  view: (code: string, id: number) => ["proof-views", code, id] as const,
  inferences: (code: string, claim: string) => ["proof-inferences", code, claim] as const,
  claims: (code: string) => ["claims", code] as const,
  elements: (code: string, claim: string) => ["claim-elements", code, claim] as const,
  arguments: (code: string, claim: string) => ["claim-arguments", code, claim] as const,
};

export const proofApi = {
  proof: (code: string, req: ProofRequest, view?: number) =>
    api<ProofResponse>(`proceedings/${code}/analysis/proof?${proofSearch(req, view)}`),
  claims: (code: string) => api<ClaimRow[]>(`proceedings/${code}/claims`),
  elements: async (code: string, claim: string) =>
    rows(await api<ElementRow[]>(`proceedings/${code}/claims/${enc(claim)}/elements`)),
  arguments: async (code: string, claim: string) =>
    rows(await api<ArgumentRow[]>(`proceedings/${code}/claims/${enc(claim)}/arguments`)),
  inferences: async (code: string, claim: string) =>
    rows(await api<InferencePayload[]>(`proceedings/${code}/analysis/inferences?claim=${enc(claim)}`)),

  /** Proof views only: the server filters by kind; views without a proof scope are dropped as well, in case an older
   * server ignores the filter. */
  views: async (code: string) =>
    rows(await api<ProofView[]>(`proceedings/${code}/analysis/graph-views?kind=proof`)).filter(
      (v) => (v.kind ? v.kind === "proof" : !!(v.config as Partial<ProofViewConfig> | undefined)?.scope),
    ),
  view: (code: string, id: number) => api<ProofView>(`proceedings/${code}/analysis/graph-views/${id}`),
  createView: (code: string, name: string, config: ProofViewConfig) =>
    api<ProofView>(`proceedings/${code}/analysis/graph-views`, json("POST", { name, kind: "proof", config })),
  updateView: (code: string, id: number, body: { revision: number; name?: string; config?: ProofViewConfig }) =>
    api<ProofView>(`proceedings/${code}/analysis/graph-views/${id}`, json("PATCH", body)),
  deleteView: (code: string, id: number) => apiDelete(`proceedings/${code}/analysis/graph-views/${id}`),
  /** Replaces every saved position of the view. Presentation only. */
  savePositions: (code: string, id: number, positions: { node_id: string; x: number; y: number; pinned: boolean }[]) =>
    api<unknown>(`proceedings/${code}/analysis/graph-views/${id}/positions`, json("PUT", { positions })).catch((e) => {
      if (e instanceof SyntaxError) return null; // 204 No Content
      throw e;
    }),
};
