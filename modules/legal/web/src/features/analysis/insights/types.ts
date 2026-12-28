/**
 * Shared contracts (key events, source origins, review impact, gaps, overview). Server endpoints under
 * /api/proceedings/<code>/analysis/. Every count is computed from rows the proceeding may see; nothing here is a
 * finding, a legal-strength score or a prediction.
 */

import type { ProofFlag } from "../proof/types";

/** "Coverage incomplete" label: present whenever a relevant job or review is incomplete. */
export interface Coverage {
  complete: boolean;
  notes: { code: string; message: string }[];
}

export interface EventRef {
  id: number;
  description: string;
  date_label: string;
  precision: string;
  cases: string[];
  disputed: boolean;
}

// ---------------------------------------------------------------- key events

export type KeyEventSort =
  | "priority"
  | "issue_coverage"
  | "degree"
  | "betweenness"
  | "articulation"
  | "independent_sources"
  | "dispute"
  | "gaps"
  | "cross_case"
  | "date";

export type Priority = "high" | "medium" | "low" | "deferred" | "not_material";

export interface KeyEventReviewPayload {
  id: number;
  revision: number;
  target: { kind: "event"; id: number } | { kind: "incident"; id: number; local_id: string };
  priority: Priority;
  priority_label: string;
  explanation: string;
  claim: string | null; // claim local id
  elements: { id: number; label: string; claim: string }[];
  reviewed_by: string;
  updated_at: string;
}

export interface SourceCounts {
  occurrences: number; // evidence uses / accounts citing a passage (every copy counted)
  items: number; // distinct evidence items
  origins: number; // distinct origins: identical bytes and reviewed origin groups count once
  supporting_origins: number;
  challenging_origins: number;
  unreviewed_candidates: number; // possible common origins not yet reviewed among these items
}

export interface KeyEventMetrics {
  issue_coverage: {
    direct_claims: string[]; // claim local ids linked to the event (ClaimEvent)
    direct_elements: { id: number; label: string; claim: string }[]; // via propositions about the event
    indirect_claims: string[]; // via incidents the event belongs to, not already direct
    // Allegation-level links with no element: propositions about the event linked to an allegation only. Listed
    // apart from direct_elements, never merged into element coverage or any sort. Optional for older servers.
    claim_level?: { claim: string; propositions: string[] }[];
  };
  cross_case: { count: number; cases: string[] }; // within the selected compare context only
  degree: number; // distinct neighbouring events in the metric projection
  betweenness: number; // 0..1, normalised, on the simple undirected metric projection
  articulation: boolean;
  component: { id: number; size: number };
  bridges_incidents: string[]; // incident local ids this event connects (>= 2 means a bridge)
  sources: SourceCounts;
  dispute: { disputed: boolean; competing_accounts: number; contrary_relations: number };
  gaps: { code: string; message: string }[];
}

export interface KeyEventRow {
  event: EventRef;
  incidents: { local_id: string; label: string }[];
  review: KeyEventReviewPayload | null; // the user's priority: separate from every metric
  metrics: KeyEventMetrics;
  explanation: string; // plain sentence built from the raw indicators
}

export interface MetricProjection {
  links: string[]; // which links joined events, e.g. ["relations", "sources"]
  description: string; // plain description of the projection the metrics were computed on
  events: number;
  edges: number;
  collapsed_parallel: number; // parallel links collapsed into one edge for the metrics
  excluded: string[]; // e.g. "Allegation and case nodes (hubs) are not part of the projection"
  truncated: boolean;
}

export interface KeyEventsResponse {
  cases: string[];
  mode: "union" | "strict";
  sort: KeyEventSort;
  projection: MetricProjection;
  rows: KeyEventRow[];
  incident_reviews: KeyEventReviewPayload[]; // reviews whose target is an incident
  coverage: Coverage;
  limits: string[]; // what the indicators do not mean
}

export interface KeyEventDetail extends KeyEventRow {
  neighbours: {
    event: EventRef;
    links: { kind: string; label: string; edge_ids: string[] }[]; // original projection edge ids (drill-down)
  }[];
  map_href: string;
  timeline_href: string;
}

// ---------------------------------------------------------------- source origins

export type OriginStatus = "proposed" | "reviewed" | "independent";

export interface ItemRef {
  id: number;
  label: string; // EV-0042
  title: string;
}

export interface OriginGroup {
  id: number;
  local_id: string; // SO1
  label: string;
  basis: string;
  review_status: OriginStatus;
  review_label: string;
  revision: number;
  members: { id: number; item: ItemRef; note: string; occurrences: number }[];
}

export interface OriginCandidate {
  key: string; // stable, e.g. "bytes:12" or "family:31"
  reason: "identical_bytes" | "repeated_attachment" | "quoted_message" | "same_family" | "similar_text";
  message: string;
  counted_once: boolean; // identical bytes are already one origin; others need review first
  items: ItemRef[];
  group: string | null; // local id of a group that already covers them
  group_status?: OriginStatus | null; // review status of that group
  comparable?: boolean; // shared text was found: the passages can be shown side by side
}

export interface OriginPassage {
  segments: { kind: "equal" | "replace" | "delete" | "insert"; left: string; right: string }[];
  same: boolean;
  shortened: boolean;
  pages: (number | null)[];
  hrefs: string[];
}

export interface OriginComparison {
  key: string;
  kind: "quoted" | "similar";
  items: ItemRef[];
  share: number;
  other_share: number;
  own_words: number; // words the first item has besides the shared text
  passages: OriginPassage[];
}

export interface OriginCheckStatus {
  total: number;
  checked: number;
  failed: number;
}

export interface OriginsResponse {
  groups: OriginGroup[];
  candidates: OriginCandidate[];
  truncated?: boolean; // present when more than 500 candidates exist
}

// ---------------------------------------------------------------- review impact

export interface ImpactStep {
  local_id: string;
  reasoning: string;
  relation: string; // "jointly required premise (group A)", "any one of (group B)", "context", "relies on I1"
  depth: number; // 1 = names the target directly
  conclusion: { kind: string; label: string };
  argument: { id: number; title: string; side: string } | null;
  review_status: string;
  flags: ProofFlag[];
  href: string;
}

export interface ImpactResponse {
  target: { kind: "prop" | "use" | "inference"; id: number; label: string };
  steps: ImpactStep[];
  arguments: { id: number; title: string; side: string }[];
  conclusions: { kind: string; id: number; label: string }[];
  challenges: { id: number; kind_label: string; target: string; reasoning: string }[];
  note: string; // "A listing only: nothing is changed, decided or deleted."
}

// ---------------------------------------------------------------- gaps

export type GapType =
  | "unsupported_premise"
  | "contested_premise"
  | "unsupported_element"
  | "missing_authority"
  | "unverified_authority"
  | "unknown_date"
  | "unprocessed_document"
  | "provenance"
  | "missing_binder"
  | "missing_document"
  | "other";

export interface GapTaskRef {
  id: number;
  status: string;
  status_label: string;
  priority: string;
  rationale: string;
  title: string;
}

export interface GapRow {
  key: string; // e.g. "prop:12:unsupported_premise"
  type: GapType;
  type_label: string;
  message: string; // neutral: a workflow prompt, never an adverse conclusion
  target: { kind: string; id: number; local_id?: string; label: string; href: string };
  claim: string | null;
  task: GapTaskRef | null;
}

export interface GapsResponse {
  rows: GapRow[];
  counts: Partial<Record<GapType, number>>;
  coverage: Coverage;
  truncated: boolean;
}

// ---------------------------------------------------------------- overview

export type OverviewKey =
  | "key_events"
  | "priority"
  | "multi_case"
  | "bridges"
  | "unsupported_elements"
  | "disputed_chronology"
  | "common_sources"
  | "contradictions"
  | "unreviewed"
  | "missing_paper"
  | "gaps";

export interface OverviewSection {
  key: OverviewKey;
  title: string;
  count: number;
  truncated: boolean;
  note?: string; // e.g. "Compare cases to list events shared between them"
  href: string; // opens the filtered key-events / gaps / map / matrix / timeline view
  rows: { id: string; label: string; detail: string; href: string }[]; // at most 8
}

export interface OverviewResponse {
  cases: string[];
  mode: "union" | "strict";
  coverage: Coverage;
  sections: OverviewSection[];
}
