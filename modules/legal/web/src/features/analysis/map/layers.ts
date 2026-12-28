import type { GraphEdge, GraphNode } from "../api";

/** The most records side by side that still read well, and the most rows one step may take. */
const WIDEST = 4;
const MOST_ROWS = 3;

/**
 * Rows for a small map: starting points first, then the records one step from them, and so on. In a row, a record
 * that points at another in the same row stands before it. A step too wide for one row takes up to three. Undefined
 * when that is not enough (use the force layout) or a record is not joined to a starting point.
 */
export function mapLayers(nodes: GraphNode[], edges: GraphEdge[]): string[][] | undefined {
  const ids = new Set(nodes.map((n) => n.id));
  const joined = new Map<string, string[]>(nodes.map((n) => [n.id, []]));
  for (const e of edges) {
    if (!ids.has(e.source) || !ids.has(e.target)) continue;
    joined.get(e.source)!.push(e.target);
    joined.get(e.target)!.push(e.source);
  }
  let row = nodes.filter((n) => n.root).map((n) => n.id);
  const seen = new Set(row);
  const rows: string[][] = [];
  while (row.length) {
    if (row.length > WIDEST * MOST_ROWS) return undefined;
    const ordered = inOrder(row, edges);
    const each = Math.ceil(ordered.length / Math.ceil(ordered.length / WIDEST));
    for (let i = 0; i < ordered.length; i += each) rows.push(ordered.slice(i, i + each));
    const next = row.flatMap((id) => joined.get(id)!).filter((id) => !seen.has(id) && seen.add(id));
    row = next;
  }
  return seen.size === ids.size && rows.length ? rows : undefined;
}

function inOrder(row: string[], edges: GraphEdge[]): string[] {
  const here = new Set(row);
  const inside = edges.filter((e) => e.source !== e.target && here.has(e.source) && here.has(e.target));
  const pointedAt = new Set(inside.map((e) => e.target));
  const out = new Set<string>();
  const visit = (id: string) => {
    if (out.has(id)) return;
    out.add(id);
    inside.filter((e) => e.source === id).forEach((e) => visit(e.target));
  };
  row.filter((id) => !pointedAt.has(id)).forEach(visit);
  row.forEach(visit);
  return [...out];
}
