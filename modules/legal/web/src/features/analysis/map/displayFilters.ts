import type { GraphEdge, GraphNode } from "../api";

export const DISPLAY_KEYS = ["party", "side", "element", "dateFrom", "dateTo", "evidenceType", "sourceStatus", "group"] as const;
export type DisplayFilters = Partial<Record<(typeof DISPLAY_KEYS)[number], string>>;

function endsInPeriod(date: string, precision?: string): string {
  if (precision === "year") return `${date.slice(0, 4)}-12-31`;
  if (precision !== "month") return date;
  const [year, month] = date.split("-").map(Number);
  return new Date(Date.UTC(year, month, 0)).toISOString().slice(0, 10);
}

function dateMatches(node: GraphNode, { dateFrom, dateTo }: DisplayFilters): boolean {
  if (!node.date_start) return false;
  const start = node.date_qualifier === "before" ? "" : node.date_start;
  const end = node.date_qualifier === "after" ? "9999-12-31" : endsInPeriod(node.date_end ?? node.date_start, node.date_precision);
  return (!dateFrom || end >= dateFrom) && (!dateTo || start <= dateTo);
}

export function displayGraph(nodes: GraphNode[], edges: GraphEdge[], filters: DisplayFilters) {
  const neighbours = (id?: string) => new Set(id ? [id, ...edges.flatMap((e) =>
    e.source === id ? [e.target] : e.target === id ? [e.source] : [])] : []);
  const party = neighbours(filters.party);
  const element = neighbours(filters.element);
  const side = new Set<string>();
  if (filters.side) {
    for (const n of nodes) {
      if (n.party_sides?.includes(filters.side)) {
        for (const id of neighbours(n.id)) side.add(id);
      }
    }
  }

  const shown = nodes.filter((node) => {
    if (filters.party && !party.has(node.id)) return false;
    if (filters.side && !side.has(node.id)) return false;
    if (filters.element && !element.has(node.id)) return false;
    if (node.kind === "event" && (filters.dateFrom || filters.dateTo) && !dateMatches(node, filters)) return false;
    if (filters.evidenceType && node.evidence_type !== undefined && node.evidence_type !== filters.evidenceType) return false;
    if (filters.sourceStatus && (node.kind === "anchor" || node.kind === "use")
      && (node.review_status ?? "recorded") !== filters.sourceStatus) return false;
    return true;
  });
  const shownIds = new Set(shown.map((n) => n.id));
  return { nodes: shown, edges: edges.filter((e) => shownIds.has(e.source) && shownIds.has(e.target)) };
}

/** Group canonical records using only the supplied, visible edges. A shared record occupies one lane. */
export function groupedRecords(nodes: GraphNode[], edges: GraphEdge[], mode?: string) {
  const groups = new Map<string, GraphNode[]>();
  const byId = new Map(nodes.map(node => [node.id, node]));
  const labels = new Map<string, Set<string>>();
  const kind = mode === "party" ? "party" : mode === "issue" ? "claim" : "incident";
  if (mode && mode !== "proceeding") {
    for (const edge of edges) {
      for (const [id, neighbour] of [[edge.source, edge.target], [edge.target, edge.source]]) {
        const other = byId.get(neighbour);
        if (other?.kind !== kind) continue;
        const related = labels.get(id) ?? new Set<string>();
        related.add(other.label);
        labels.set(id, related);
      }
    }
  }
  for (const node of nodes) {
    let name = "";
    if (mode === "proceeding") name = node.cases.join(" · ");
    else if (mode) name = node.kind === kind ? node.label : [...(labels.get(node.id) ?? [])].sort().join(" · ") || "Unassigned";
    const lane = groups.get(name) ?? [];
    lane.push(node);
    groups.set(name, lane);
  }
  return [...groups].sort(([a], [b]) => a.localeCompare(b));
}
