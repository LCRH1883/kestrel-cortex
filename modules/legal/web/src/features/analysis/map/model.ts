// Relationship map: labels, URL state and small helpers shared by the map, table and inspector.

import type { DisputeState, EdgeFamily, GraphEdge, GraphMode, GraphNode, GraphRequest, NodeKind, ReviewStatus } from "../api";

export const FAMILIES: { value: EdgeFamily; label: string }[] = [
  { value: "issue", label: "Issues and allegations" },
  { value: "support", label: "Support and contradiction" },
  { value: "provenance", label: "Source provenance" },
  { value: "participation", label: "Participation" },
  { value: "timeline", label: "Timeline order" },
  { value: "causal", label: "Causal hypotheses" },
  { value: "membership", label: "Incident membership" },
];
const FAMILY_VALUES = FAMILIES.map((f) => f.value);

export const KIND_LABEL: Record<NodeKind, string> = {
  claim: "Allegation",
  element: "Element",
  prop: "Proposition",
  event: "Event",
  incident: "Incident",
  use: "Evidence use",
  anchor: "Source passage",
  party: "Party",
  pin: "Authority pinpoint",
};

/** Cytoscape node shape per kind: kind is never shown by colour alone. */
export const KIND_SHAPE: Record<NodeKind, string> = {
  incident: "round-rectangle",
  event: "round-rectangle",
  anchor: "tag",
  use: "rhomboid",
  claim: "hexagon",
  element: "barrel",
  prop: "rectangle",
  party: "octagon",
  pin: "cut-rectangle",
};

export function reviewLabel(r: ReviewStatus | null | undefined): string {
  if (r === "reviewed") return "Reviewed";
  if (r === "proposed") return "Proposed, not yet reviewed";
  if (r === "rejected") return "Rejected";
  return "Recorded link";
}

export function disputeLabel(d: DisputeState | null | undefined): string | null {
  if (d === "disputed") return "Disputed";
  if (d === "undisputed") return "Not disputed";
  if (d === "admitted") return "Admitted";
  if (d === "unknown") return "Not yet known";
  return null;
}

export const DIRECTION_TEXT: Record<string, { dot: string; label: string }> = {
  supports: { dot: "supports", label: "Supports" },
  challenges: { dot: "contradicts", label: "Challenges" },
  qualifies: { dot: "limiting", label: "Qualifies" },
};

/** Plain meaning of an edge in its own recorded direction (never the walked direction). */
const MEANING: Record<string, string> = {
  PART_OF: "is an element of",
  RELATES_TO_ISSUE: "relates to",
  ABOUT: "is about",
  CITES: "refers to the exact passage",
  SUPPORTS: "is used to support",
  CONTRADICTS: "is used to contradict",
  QUALIFIES: "is used to qualify",
  DESCRIBES: "describes",
  PARTICIPATED_IN: "took part in",
  PRECEDES: "is recorded as before",
  CAUSES: "is said to have caused",
  CONTRIBUTED_TO: "is said to have contributed to",
  RESULTED_IN: "is said to have resulted in",
  DEPENDS_ON: "is said to depend on",
  ALTERNATIVE_EXPLANATION: "is put forward as an alternative explanation of",
  MEMBER_OF: "is recorded as a member of",
  GOVERNED_BY: "is governed by",
  SAME_SOURCE: "was reviewed as the same source as",
};

export function meaning(kind: string): string {
  return MEANING[kind] ?? kind.toLowerCase().replace(/_/g, " ");
}

export function edgeText(e: GraphEdge): string {
  return `${e.label || meaning(e.kind)}${e.dispute_state === "disputed" ? " · disputed" : ""}`;
}

export function nodeText(n: GraphNode | undefined, id: string): string {
  return n ? n.label : id;
}

// ---- URL state: ?root=…&compare=…&mode=…&depth=…&family=…&review=…&rejected=1&view=…&sel=… ----

export function readRequest(params: URLSearchParams): GraphRequest {
  const depth = Number(params.get("depth"));
  const families = params.getAll("family").filter((f): f is EdgeFamily => FAMILY_VALUES.includes(f as EdgeFamily));
  return {
    roots: params.getAll("root"),
    compare: params.getAll("compare"),
    mode: (params.get("mode") === "strict" ? "strict" : "union") as GraphMode,
    depth: depth >= 1 && depth <= 3 ? depth : 1,
    families: families.length === FAMILY_VALUES.length ? [] : families,
    review: params.get("review") === "reviewed" ? "reviewed" : "all",
    include_rejected: params.get("rejected") === "1",
  };
}

/** Writes a request into the URL (leaving source, sel and view alone). */
export function writeRequest(prev: URLSearchParams, req: GraphRequest): URLSearchParams {
  const next = new URLSearchParams(prev);
  for (const k of ["root", "compare", "mode", "depth", "family", "review", "rejected"]) next.delete(k);
  req.roots.forEach((r) => next.append("root", r));
  req.compare.forEach((c) => next.append("compare", c));
  if (req.mode !== "union") next.set("mode", req.mode);
  if (req.depth !== 1) next.set("depth", String(req.depth));
  if (req.families.length && req.families.length < FAMILY_VALUES.length) req.families.forEach((f) => next.append("family", f));
  if (req.review !== "all") next.set("review", req.review);
  if (req.include_rejected) next.set("rejected", "1");
  return next;
}

/** A view's stored config, tolerating missing keys. */
export function configRequest(c: Partial<GraphRequest> | null | undefined): GraphRequest {
  return {
    roots: c?.roots ?? [],
    compare: c?.compare ?? [],
    mode: c?.mode === "strict" ? "strict" : "union",
    depth: c?.depth && c.depth >= 1 && c.depth <= 3 ? c.depth : 1,
    families: (c?.families ?? []).filter((f) => FAMILY_VALUES.includes(f)),
    review: c?.review === "reviewed" ? "reviewed" : "all",
    include_rejected: !!c?.include_rejected,
  };
}

/** "Open in …" wording for a node's deep link. */
export function hrefTarget(href: string): string {
  if (href.includes("source=")) return "Open the source";
  if (href.includes("/analysis/matrix")) return "Open in the evidence matrix";
  if (href.includes("/chronology")) return "Open in the chronology";
  if (href.includes("/claims/")) return "Open the allegation worksheet";
  if (href.includes("/authorities")) return "Open in authorities";
  return "Open";
}
