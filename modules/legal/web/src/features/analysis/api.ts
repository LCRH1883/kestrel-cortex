// Types and calls for the analysis workspace (server/analysis). The claim-element matrix.

import { api, type ParagraphRef, type PositionDetail, type ProceedingParty, type Stance } from "@caseorg/api-client/api";
import type { EvidenceUse } from "@caseorg/viewers/pdf/types";
import type { AuthorityUse } from "../authorities/types";
import type { UseWithPaper } from "../claims/legalApi";

export type ReviewStatus = "proposed" | "reviewed" | "rejected";
export type DisputeState = "unknown" | "undisputed" | "disputed" | "admitted";
export type LinkRole = "supports" | "challenges" | "necessary" | "background";
export type Direction = "supports" | "contradicts" | "context";

export interface Gap {
  code: string;
  message: string;
}

export type EvidenceGroups = Record<Direction, UseWithPaper[]>;
export type SourceCounts = Record<Direction, { uses: number; distinct_sources: number }>;

export interface PropositionPosition {
  id: number;
  party: ProceedingParty;
  stance: Stance;
  stance_label: string;
  summary: string;
  paragraph: ParagraphRef | null;
  source: { anchor_id: number; label: string; version: number; page_start: number | null } | null;
  source_hidden: boolean;
}

export interface PropositionSummary {
  id: number;
  local_id: string;
  text: string;
  original_text: string;
  advanced_by: ProceedingParty | null;
  paragraph: ParagraphRef | null;
  event: { id: number; description: string; date_label: string } | null;
  review_status: ReviewStatus;
  dispute_state: DisputeState;
  dispute_label: string;
  notes: string;
  revision: number;
}

export interface PropositionRow extends PropositionSummary {
  positions: PropositionPosition[];
  evidence: EvidenceGroups;
  counts: SourceCounts;
  gaps: Gap[];
}

export interface LinkRow {
  link_id: number;
  role: LinkRole;
  role_label: string;
  reasoning: string;
  review_status: ReviewStatus;
  proposition: PropositionRow;
}

export interface ElementRow {
  id: number;
  claim: string;
  parent_id: number | null;
  label: string;
  description: string;
  order: number;
  jurisdiction: string;
  stage: string;
  burden_party: ProceedingParty | null;
  template_source: string;
  review_status: ReviewStatus;
  revision: number;
  authorities: AuthorityUse[];
  propositions: LinkRow[];
  gaps: Gap[];
}

/** "Brought by Jane Smith · against Defendants (jointly and severally)"; falls back to the advancing party. */
export function claimSidesText(c: MatrixClaim, shortName: (p: ProceedingParty) => string): string {
  const by = c.brought_by || (c.advanced_by ? shortName(c.advanced_by) : "");
  const against = c.against ? `against ${c.against}${c.against_joinder ? ` (${c.against_joinder.toLowerCase()})` : ""}` : "";
  return [by && `Brought by ${by}`, against].filter(Boolean).join(" · ");
}

export interface RegisterPleading extends ParagraphRef {
  kind: "register";
  family_id: number;
  page: number | null;
  anchor_id: number | null;
  evidence_label: string | null;
  evidence_version: number | null;
}

export interface MatrixPosition extends Omit<PositionDetail, "stance"> {
  stance: Stance | "consents" | "opposes" | "no_position";
  paragraph: (ParagraphRef & { kind?: "legacy" }) | RegisterPleading | null;
  answers?: RegisterPleading;
  /** The answer was given in an earlier version of the response, and nobody has said it still stands. */
  amended_since?: { state: string; state_label: string; version_id: number; version_number: number; labels: string[] };
  qualification_text?: string;
}

export interface MatrixClaim {
  id: number;
  local_id: string;
  title: string;
  status: string;
  advanced_by: ProceedingParty | null;
  /** Both sides as text, groups by name: "Jane Smith", "Defendants"; "" when not chosen. */
  brought_by?: string;
  against?: string;
  /** "Jointly and severally" etc.; "" when not stated. */
  against_joinder?: string;
  pleaded: ParagraphRef[];
  register_pleaded?: RegisterPleading[];
  positions: MatrixPosition[];
  evidence: EvidenceGroups;
  counts: SourceCounts;
  authorities: AuthorityUse[];
  elements: ElementRow[];
  propositions: LinkRow[];
  gaps: Gap[];
}

export interface Matrix {
  proceeding: string;
  has_binders: boolean;
  parties: ProceedingParty[];
  claims: MatrixClaim[];
}

export interface PropositionDetail extends PropositionSummary {
  evidence_uses: EvidenceUse[];
  positions: PropositionPosition[];
  links: { link_id: number; claim: string; element_id: number | null; role: LinkRole; reasoning: string; review_status: ReviewStatus }[];
}

export const matrixQuery = (code: string, claim?: string) => ({
  queryKey: ["matrix", code, claim ?? "*"],
  queryFn: () => api<Matrix>(`proceedings/${code}/analysis/issue-matrix${claim ? `?claim=${encodeURIComponent(claim)}` : ""}`),
});

const json = (method: string, body: unknown): RequestInit => ({ method, body: JSON.stringify(body) });

export interface ElementInput {
  label?: string;
  description?: string;
  jurisdiction?: string;
  stage?: string;
  template_source?: string;
  review_status?: ReviewStatus;
  parent_id?: number | null;
  burden_party_id?: number | null;
  revision?: number;
}

export interface PropositionInput {
  text?: string;
  original_text?: string;
  advanced_by_id?: number | null;
  paragraph_id?: number | null;
  dispute_state?: DisputeState;
  review_status?: ReviewStatus;
  notes?: string;
  revision?: number;
  link?: { claim: string; element_id?: number | null; role?: LinkRole; reasoning?: string };
}

export const analysisApi = {
  createElement: (code: string, claim: string, body: ElementInput) =>
    api<ElementRow>(`proceedings/${code}/claims/${encodeURIComponent(claim)}/elements`, json("POST", body)),
  updateElement: (code: string, id: number, body: ElementInput) =>
    api<ElementRow>(`proceedings/${code}/analysis/elements/${id}`, json("PATCH", body)),
  createProposition: (code: string, body: PropositionInput) =>
    api<PropositionSummary>(`proceedings/${code}/analysis/propositions`, json("POST", body)),
  updateProposition: (code: string, localId: string, body: PropositionInput) =>
    api<PropositionSummary>(`proceedings/${code}/analysis/propositions/${encodeURIComponent(localId)}`, json("PATCH", body)),
  proposition: (code: string, localId: string) =>
    api<PropositionDetail>(`proceedings/${code}/analysis/propositions/${encodeURIComponent(localId)}`),
  addPosition: (
    code: string,
    localId: string,
    body: { party_id: number; stance: Stance; summary?: string; paragraph_id?: number | null },
  ) =>
    api<PropositionPosition>(
      `proceedings/${code}/analysis/propositions/${encodeURIComponent(localId)}/positions`,
      json("POST", body),
    ),
  linkProposition: (code: string, localId: string, body: NonNullable<PropositionInput["link"]>) =>
    api<{ claim: string }>(`proceedings/${code}/analysis/propositions/${encodeURIComponent(localId)}/links`, json("POST", body)),
  updateLink: (code: string, linkId: number, body: { role?: LinkRole; reasoning?: string; review_status?: ReviewStatus }) =>
    api<unknown>(`proceedings/${code}/analysis/proposition-links/${linkId}`, json("PATCH", body)),
};

export const REVIEW_OPTIONS: { value: ReviewStatus; label: string }[] = [
  { value: "proposed", label: "Proposed" },
  { value: "reviewed", label: "Reviewed" },
  { value: "rejected", label: "Rejected" },
];

export const DISPUTE_OPTIONS: { value: DisputeState; label: string }[] = [
  { value: "unknown", label: "Not yet known" },
  { value: "undisputed", label: "Not disputed" },
  { value: "disputed", label: "Disputed" },
  { value: "admitted", label: "Admitted" },
];

export const ROLE_OPTIONS: { value: LinkRole; label: string }[] = [
  { value: "necessary", label: "Necessary" },
  { value: "supports", label: "Supports" },
  { value: "challenges", label: "Challenges" },
  { value: "background", label: "Background" },
];

// ---- relationship map (server/analysis/api_graph.py, api_writes.py) ----

export type NodeKind = "claim" | "element" | "prop" | "event" | "incident" | "use" | "anchor" | "party" | "pin";
export type EdgeFamily = "issue" | "provenance" | "support" | "participation" | "timeline" | "causal" | "membership";
export type GraphMode = "union" | "strict";
export type RelationDirection = "supports" | "challenges" | "qualifies";

export interface GraphNode {
  id: string;
  kind: NodeKind;
  label: string;
  sublabel?: string | null;
  cases: string[];
  root?: boolean;
  review_status: ReviewStatus | null;
  dispute_state: DisputeState | null;
  href: string | null;
  detail?: Record<string, unknown> | null;
  date_start?: string | null;
  date_end?: string | null;
  date_precision?: string;
  date_qualifier?: string;
  evidence_type?: string;
  party_sides?: string[];
}

export interface GraphSource {
  anchor_id: number;
  label: string;
  version: number;
  page_start: number | null;
  page_end: number | null;
  /** "PDF p. 5", "TR-0002 45:4". */
  where?: string;
  quote: string;
  /** A transcript's lines without the file's line numbers, to show instead of `quote`. */
  words?: string;
  direction: RelationDirection;
  note: string;
}

export interface GraphEdge {
  id: string;
  source: string;
  target: string;
  kind: string;
  family: EdgeFamily;
  label: string;
  cases: string[];
  review_status: ReviewStatus | null;
  dispute_state: DisputeState | null;
  proponent?: string | null;
  explanation?: string | null;
  record?: { type: string; id: number } | null;
  sources?: GraphSource[];
}

export interface GraphPosition {
  x: number;
  y: number;
  pinned: boolean;
}

export interface Graph {
  cases: { code: string; title: string }[];
  mode: GraphMode;
  nodes: GraphNode[];
  edges: GraphEdge[];
  positions: Record<string, GraphPosition>;
  truncated: boolean;
  limits: { nodes: number; edges: number; depth: number };
}

export interface GraphRequest {
  roots: string[];
  compare: string[];
  mode: GraphMode;
  depth: number;
  /** Empty = every family. */
  families: EdgeFamily[];
  review: "all" | "reviewed";
  include_rejected: boolean;
  display?: Record<string, string | undefined>;
}

export interface PathHop {
  edge: string;
  from: string;
  to: string;
  kind: string;
  family: EdgeFamily;
  reversed: boolean;
}

export interface GraphPath {
  nodes: string[];
  hops: PathHop[];
  length: number;
  /** Cases the path draws on. */
  cases: string[];
  /** Cases in which every hop is eligible. */
  common_cases?: string[];
}

export interface PathResult {
  paths: GraphPath[];
  nodes: GraphNode[];
  edges: GraphEdge[];
  message: string | null;
  truncated?: boolean;
}

export interface IncidentRow {
  id: number;
  local_id: string;
  label: string;
  summary?: string;
  member_count?: number;
  revision?: number;
}

export interface GraphView {
  id: number;
  name: string;
  config: GraphRequest;
  revision: number;
}

/** Query string for GET graph: repeatable root/compare/family. */
export function graphSearch(req: GraphRequest, view?: number): string {
  const q = new URLSearchParams();
  req.roots.forEach((r) => q.append("root", r));
  req.compare.forEach((c) => q.append("compare", c));
  q.set("mode", req.mode);
  q.set("depth", String(req.depth));
  req.families.forEach((f) => q.append("family", f));
  q.set("review", req.review);
  q.set("include_rejected", req.include_rejected ? "1" : "0");
  if (view) q.set("view", String(view));
  return q.toString();
}

/** Lists may come back bare or wrapped ({results: […]}). */
function rows<T>(data: T[] | { results: T[] }): T[] {
  return Array.isArray(data) ? data : (data?.results ?? []);
}

export const graphApi = {
  graph: (code: string, req: GraphRequest, view?: number) =>
    api<Graph>(`proceedings/${code}/analysis/graph?${graphSearch(req, view)}`),
  paths: (code: string, from: string, to: string, req: GraphRequest) =>
    api<PathResult>(
      `proceedings/${code}/analysis/paths`,
      json("POST", {
        from,
        to,
        compare: req.compare,
        mode: req.mode,
        ...(req.families.length ? { families: req.families } : {}),
        max_depth: 4,
        max_paths: 5,
        review: req.review,
        include_rejected: req.include_rejected,
      }),
    ),
  incidents: async (code: string) =>
    rows(await api<IncidentRow[] | { results: IncidentRow[] }>(`proceedings/${code}/analysis/incidents`)),
  views: async (code: string) =>
    rows(await api<GraphView[] | { results: GraphView[] }>(`proceedings/${code}/analysis/graph-views?kind=relationship`)),
  createView: (code: string, name: string, config: GraphRequest) =>
    api<GraphView>(`proceedings/${code}/analysis/graph-views`, json("POST", { name, kind: "relationship", config })),
  updateView: (code: string, id: number, body: { revision: number; name?: string; config?: GraphRequest }) =>
    api<GraphView>(`proceedings/${code}/analysis/graph-views/${id}`, json("PATCH", body)),
  savePositions: (code: string, id: number, positions: { node_id: string; x: number; y: number; pinned: boolean }[]) =>
    api<unknown>(`proceedings/${code}/analysis/graph-views/${id}/positions`, json("PUT", { positions })).catch((e) => {
      // 204 No Content has no JSON body.
      if (e instanceof SyntaxError) return null;
      throw e;
    }),
};
