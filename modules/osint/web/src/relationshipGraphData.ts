import { api } from "@caseorg/api-client/http";
import { investigationUrl } from "./data";
import { relationshipsPath } from "./entityData";
import type { Confidence } from "./reportData";

export interface GraphEdge {
  id: number; source: number; target: number; kind: string; confidence: Confidence; citation_count: number;
}
export interface GraphPage {
  nodes: { id: number; label: string }[]; edges: GraphEdge[]; total: number; page: number; page_size: number;
}
export interface GraphView {
  entity?: number; confidence?: Confidence; page?: number; edge?: number;
}
export const confidenceLabels: Record<Confidence, string> = {
  high: "High", medium: "Medium", low: "Low", unassessed: "Unassessed",
};

export function graphUrl(id: number, view: GraphView = {}) {
  const params = new URLSearchParams({ view: "graph" });
  if (view.entity) params.set("entity", String(view.entity));
  if (view.confidence) params.set("confidence", view.confidence);
  if (view.page) params.set("page", String(view.page));
  if (view.edge) params.set("edge", String(view.edge));
  return investigationUrl(id) + "?" + params;
}

export function readGraphView(params: URLSearchParams): GraphView {
  function positive(key: string) {
    const raw = params.get(key);
    const value = Number(raw);
    return raw && /^[1-9]\d*$/.test(raw) && Number.isSafeInteger(value) ? value : undefined;
  }
  const confidence = params.get("confidence");
  return { entity: positive("entity"), page: positive("page"), edge: positive("edge"),
    confidence: confidence && Object.hasOwn(confidenceLabels, confidence) ? confidence as Confidence : undefined };
}

export function loadGraph(id: number, view: GraphView, signal: AbortSignal) {
  const query = new URLSearchParams();
  if (view.entity) query.set("entity_id", String(view.entity));
  if (view.confidence) query.set("confidence", view.confidence);
  if (view.page) query.set("page", String(view.page));
  else if (view.edge) query.set("edge_id", String(view.edge));
  return api<GraphPage>(relationshipsPath(id) + "/graph?" + query, { signal });
}
