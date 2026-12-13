/**
 * Shared analysis context: the selected record, compared cases and visibility mode travel between
 * the Matrix, Map, Incidents and Timeline tabs in the URL, so every tab re-checks them against what the case may
 * see. Nothing case-specific is cached across tabs.
 *
 * URL keys, the same on every tab:
 *   compare=C2 (repeatable)   mode=union|strict   event=<event id>   incident=<incident local id, e.g. INC-1>
 *   claim=<claim local id>    from=YYYY-MM-DD   to=YYYY-MM-DD (timeline window)
 *   argument=<argument id>    inference=<inference local id, e.g. I1> (proof map)
 * The map keeps its own ?root=/sel= keys; analysisHref translates event/incident into map roots.
 * Overview, Key events and Gaps carry compare/mode, plus event (key events) and claim (key events, gaps).
 */

export interface AnalysisContext {
  compare?: string[];
  mode?: string;
  event?: number | string;
  incident?: string;
  /** Map node id of the incident (incident:<db id>), when known; the map needs ids, not local ids. */
  incidentNode?: string;
  claim?: string;
  argument?: string;
  inference?: string;
  from?: string;
  to?: string;
}

/** The context keys worth carrying from the current URL to another analysis tab. */
export function sharedContext(params: URLSearchParams): AnalysisContext {
  const sel = params.get("sel") ?? "";
  const roots = params.getAll("root");
  const event = params.get("event") ?? (sel.startsWith("event:") ? sel.slice(6) : undefined);
  const incidentNode = sel.startsWith("incident:") ? sel : roots.find((r) => r.startsWith("incident:"));
  return {
    compare: params.getAll("compare"),
    mode: params.get("mode") ?? undefined,
    event: event ?? undefined,
    incident: params.get("incident") ?? undefined,
    incidentNode,
    claim: params.get("claim") ?? undefined,
    argument: params.get("argument") ?? undefined,
    inference: params.get("inference") ?? undefined,
    from: params.get("from") ?? undefined,
    to: params.get("to") ?? undefined,
  };
}

export function analysisHref(
  code: string,
  tab: "overview" | "matrix" | "map" | "incidents" | "timeline" | "proof" | "key-events" | "gaps" | "documents" | "suggestions",
  ctx: AnalysisContext = {},
) {
  const q = new URLSearchParams();
  for (const c of ctx.compare ?? []) q.append("compare", c);
  // The matrix and timeline speak "all"/"union" differently; strict is the only value worth carrying.
  if (ctx.mode === "strict") q.set("mode", "strict");
  if (tab === "map") {
    if (ctx.event) q.append("root", `event:${ctx.event}`);
    if (ctx.incidentNode) q.append("root", ctx.incidentNode);
    if (ctx.event) q.set("sel", `event:${ctx.event}`);
    return `/c/${code}/analysis/map${q.size ? `?${q}` : ""}`;
  }
  if (tab === "proof") {
    if (ctx.argument) q.set("argument", ctx.argument);
    else if (ctx.claim) q.set("claim", ctx.claim);
    if (ctx.inference) q.set("inference", ctx.inference);
    return `/c/${code}/analysis/proof${q.size ? `?${q}` : ""}`;
  }
  if (tab === "overview") {
    return `/c/${code}/analysis/overview${q.size ? `?${q}` : ""}`;
  }
  if (tab === "documents") return `/c/${code}/analysis/documents`;
  if (tab === "suggestions") {
    return `/c/${code}/analysis/suggestions${q.size ? `?${q}` : ""}`;
  }
  if (tab === "key-events" || tab === "gaps") {
    if (tab === "key-events" && ctx.event) q.set("event", String(ctx.event));
    if (ctx.claim) q.set("claim", ctx.claim);
    return `/c/${code}/analysis/${tab}${q.size ? `?${q}` : ""}`;
  }
  if (tab === "matrix") {
    if (ctx.claim) q.set("claim", ctx.claim);
    return `/c/${code}/analysis/matrix${q.size ? `?${q}` : ""}`;
  }
  if (ctx.event) q.set("event", String(ctx.event));
  if (tab === "incidents") {
    return `/c/${code}/analysis/incidents${ctx.incident ? `/${encodeURIComponent(ctx.incident)}` : ""}${q.size ? `?${q}` : ""}`;
  }
  if (ctx.incident) q.set("incident", ctx.incident);
  if (ctx.claim) q.set("claim", ctx.claim);
  if (ctx.from) q.set("from", ctx.from);
  if (ctx.to) q.set("to", ctx.to);
  return `/c/${code}/analysis/timeline${q.size ? `?${q}` : ""}`;
}
