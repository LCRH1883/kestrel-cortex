// Calls and URL state for the key-events page: GET key-events, key-events/<id> and the user's priority reviews
// (key-event-reviews). Response shapes live in ../insights/types.ts. Nothing here computes or combines indicators;
// the server sorts by one indicator at a time.

import { api } from "@caseorg/api-client/api";
import { apiDelete } from "../../claims/legalApi";
import type {
  KeyEventDetail,
  KeyEventReviewPayload,
  KeyEventSort,
  KeyEventsResponse,
  OverviewResponse,
  Priority,
} from "../insights/types";

export type LinkKind = "relations" | "sources" | "participants";
export const LINK_KINDS: { value: LinkKind; label: string; help: string }[] = [
  { value: "relations", label: "Recorded relations", help: "Two events joined by a relation you or a suggestion recorded." },
  { value: "sources", label: "Shared source passages", help: "Two events whose accounts or uses cite the same passage." },
  {
    value: "participants",
    label: "Shared parties",
    help: "Two events naming the same party. Off by default: one party in every event links everything.",
  },
];
export const DEFAULT_LINKS: LinkKind[] = ["relations", "sources"];

export interface KeyEventsRequest {
  compare: string[];
  mode: "union" | "strict";
  links: LinkKind[];
  sort?: KeyEventSort;
  claim?: string;
  incident?: string;
}

/** Sort choices: one indicator at a time, never a combined ranking. */
export const SORTS: { value: KeyEventSort; label: string }[] = [
  { value: "degree", label: "Connected events (degree)" },
  { value: "betweenness", label: "Betweenness" },
  { value: "articulation", label: "Joins parts of the projection" },
  { value: "issue_coverage", label: "Issue coverage" },
  { value: "independent_sources", label: "Distinct origins" },
  { value: "dispute", label: "Dispute" },
  { value: "gaps", label: "Gaps" },
  { value: "cross_case", label: "Cases" },
  { value: "priority", label: "Your priority" },
  { value: "date", label: "Date" },
];
const SORT_VALUES = new Set<string>(SORTS.map((s) => s.value));
const LINK_VALUES = new Set<string>(LINK_KINDS.map((l) => l.value));

export function readRequest(params: URLSearchParams): KeyEventsRequest {
  const rawLinks = params.get("links");
  const links = rawLinks === null ? DEFAULT_LINKS : (rawLinks.split(",").filter((l) => LINK_VALUES.has(l)) as LinkKind[]);
  const sort = params.get("sort") ?? undefined;
  return {
    compare: params.getAll("compare").filter(Boolean),
    mode: params.get("mode") === "strict" ? "strict" : "union",
    links: links.length ? links : DEFAULT_LINKS,
    sort: sort && SORT_VALUES.has(sort) ? (sort as KeyEventSort) : undefined,
    claim: params.get("claim") || undefined,
    incident: params.get("incident") || undefined,
  };
}

/** Writes the request into a copy of the URL params, keeping unrelated keys (event, reader keys). */
export function writeRequest(prev: URLSearchParams, req: KeyEventsRequest): URLSearchParams {
  const next = new URLSearchParams(prev);
  next.delete("compare");
  for (const c of req.compare) next.append("compare", c);
  if (req.mode === "strict") next.set("mode", "strict");
  else next.delete("mode");
  const sameLinks = req.links.length === DEFAULT_LINKS.length && DEFAULT_LINKS.every((l) => req.links.includes(l));
  if (sameLinks) next.delete("links");
  else next.set("links", req.links.join(","));
  for (const k of ["sort", "claim", "incident"] as const) {
    const v = req[k];
    if (v) next.set(k, v);
    else next.delete(k);
  }
  return next;
}

function contextQuery(req: Pick<KeyEventsRequest, "compare" | "mode"> & Partial<KeyEventsRequest>, withFilters: boolean) {
  const q = new URLSearchParams();
  for (const c of req.compare) q.append("compare", c);
  q.set("mode", req.mode);
  if (req.links) q.set("links", req.links.join(","));
  if (withFilters) {
    if (req.sort) q.set("sort", req.sort);
    if (req.claim) q.set("claim", req.claim);
    if (req.incident) q.set("incident", req.incident);
  }
  return q.toString();
}

export const keyEventsQuery = (code: string, req: KeyEventsRequest) => ({
  queryKey: ["key-events", code, contextQuery(req, true)],
  queryFn: () => api<KeyEventsResponse>(`proceedings/${code}/analysis/key-events?${contextQuery(req, true)}`),
});

export const keyEventDetailQuery = (code: string, id: number | undefined, req: KeyEventsRequest) => ({
  queryKey: ["key-event", code, id, contextQuery(req, false)],
  queryFn: () => api<KeyEventDetail>(`proceedings/${code}/analysis/key-events/${id}?${contextQuery(req, false)}`),
  enabled: id !== undefined,
});

export const overviewQuery = (code: string, compare: string[], mode: "union" | "strict") => ({
  queryKey: ["analysis-overview", code, contextQuery({ compare, mode }, false)],
  queryFn: () => api<OverviewResponse>(`proceedings/${code}/analysis/overview?${contextQuery({ compare, mode }, false)}`),
});

export interface ReviewInput {
  priority?: Priority;
  explanation?: string;
  claim?: string | null;
  element_ids?: number[];
}

const json = (method: string, body: unknown): RequestInit => ({ method, body: JSON.stringify(body) });

export const reviewApi = {
  create: (code: string, body: ReviewInput & { event_id: number }) =>
    api<KeyEventReviewPayload>(`proceedings/${code}/analysis/key-event-reviews`, json("POST", body)),
  update: (code: string, id: number, body: ReviewInput & { revision: number }) =>
    api<KeyEventReviewPayload>(`proceedings/${code}/analysis/key-event-reviews/${id}`, json("PATCH", body)),
  remove: (code: string, id: number) => apiDelete(`proceedings/${code}/analysis/key-event-reviews/${id}`),
};

/** The user's priority in words. Shown with its own mark (shape, not colour alone), never mixed with an indicator. */
export const PRIORITY_TEXT: Record<Priority, { label: string; short: string }> = {
  high: { label: "High priority", short: "High" },
  medium: { label: "Medium priority", short: "Medium" },
  low: { label: "Low priority", short: "Low" },
  deferred: { label: "Deferred", short: "Deferred" },
  not_material: { label: "Not material", short: "Not material" },
};
export const PRIORITIES = Object.keys(PRIORITY_TEXT) as Priority[];
/** Deferred and not material dismiss a candidate: the explanation is the rationale and is required. */
export const NEEDS_RATIONALE = new Set<Priority>(["deferred", "not_material"]);
