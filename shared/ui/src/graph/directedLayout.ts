/** The layout keeps directly connected nodes in the same or adjacent columns. */
export interface GraphNode { id: number; label: string; href: string }
export interface GraphEdge { id: number; source: number; target: number; label: string; href: string; annotation?: string }
interface Point { x: number; y: number }
interface Box extends Point { width: number; height: number }
export interface PlacedNode extends GraphNode, Point {}
export interface PlacedEdge extends GraphEdge, Box { path: string; sourceLabel: string; targetLabel: string }

export const nodeWidth = 160;
export const nodeHeight = 52;
const columnStep = 352;
const rowStep = 104;
const margin = 28;

function overlaps(a: Box, b: Box) {
  return Math.abs(a.x - b.x) < (a.width + b.width) / 2 + 6 && Math.abs(a.y - b.y) < (a.height + b.height) / 2 + 6;
}

function positionNodes(root: number, adjacent: Map<number, Set<number>>, records: Map<number, GraphNode>, seen: Set<number>) {
  let layer = [root];
  let column = 0;
  const nodes: PlacedNode[] = [];
  seen.add(root);
  while (layer.length) {
    const next: number[] = [];
    layer.forEach((id, row) => {
      nodes.push({ ...records.get(id)!, x: column * columnStep, y: (row - (layer.length - 1) / 2) * rowStep });
      for (const neighbor of adjacent.get(id)!) {
        if (!seen.has(neighbor)) {
          seen.add(neighbor);
          next.push(neighbor);
        }
      }
    });
    layer = next;
    column++;
  }
  return nodes;
}

function route(edge: GraphEdge, source: PlacedNode, target: PlacedNode, lane: number, lanes: number, occupied: Box[]): PlacedEdge {
  const loop = source.id === target.id;
  const vertical = source.x === target.x;
  // Spread arrowheads along the node boundary when several assertions share the same pair.
  const port = lanes === 1 ? 0 : (lane / (lanes - 1) - 0.5) * (nodeHeight - 20);
  const width = Math.min(154, Math.max(46, Math.max(edge.label.length, edge.annotation?.length ?? 0) * 7.7 + 24));
  const height = edge.annotation ? 36 : 24;
  const box = { x: (source.x + target.x) / 2, y: (source.y + target.y) / 2, width, height };
  if (loop) box.y -= nodeHeight / 2 + 36 + lane * 44;
  else if (vertical) box.x += nodeWidth / 2 + width / 2 + 24 + lane * (width + 12);
  else box.y += (lane - (lanes - 1) / 2) * 44;

  // Move the label and its curve together so every assertion remains independently clickable.
  const original = { ...box };
  for (let step = 1; occupied.some(other => overlaps(box, other)); step++) {
    if (loop) box.y = original.y - step * 44;
    else if (vertical) box.x = original.x + step * (width + 12);
    else box.y = original.y + (step % 2 ? 1 : -1) * Math.ceil(step / 2) * 44;
  }
  occupied.push(box);
  const { x, y } = box;
  let path: string;
  if (loop) {
    const top = source.y - nodeHeight / 2;
    const left = x - nodeWidth / 3 + port, right = x + nodeWidth / 3 + port;
    path = `M ${left} ${top} Q ${left} ${y} ${x} ${y} Q ${right} ${y} ${right} ${top - 2}`;
  } else if (vertical) {
    const side = source.x + nodeWidth / 2;
    path = `M ${side} ${source.y + port} Q ${x} ${source.y + port} ${x} ${y} Q ${x} ${target.y + port} ${side + 2} ${target.y + port}`;
  } else {
    const direction = Math.sign(target.x - source.x);
    const start = source.x + direction * nodeWidth / 2;
    const end = target.x - direction * (nodeWidth / 2 + 2);
    const inset = (end - start) / 4;
    path = `M ${start} ${source.y + port} C ${start + inset} ${source.y + port} ${x - inset} ${y} ${x} ${y} S ${end - inset} ${target.y + port} ${end} ${target.y + port}`;
  }
  return { ...edge, ...box, path, sourceLabel: source.label, targetLabel: target.label };
}

function connect(nodes: PlacedNode[], outgoing: Map<number, GraphEdge[]>) {
  const lookup = new Map(nodes.map(n => [n.id, n]));
  const pairs = new Map<string, GraphEdge[]>();
  for (const node of nodes) for (const edge of outgoing.get(node.id) ?? []) {
    const pair = Math.min(edge.source, edge.target) + "/" + Math.max(edge.source, edge.target);
    const group = pairs.get(pair) ?? [];
    group.push(edge);
    pairs.set(pair, group);
  }
  const occupied = nodes.map(n => ({ x: n.x, y: n.y, width: nodeWidth, height: nodeHeight }));
  const edges: PlacedEdge[] = [];
  for (const group of pairs.values()) {
    group.sort((a, b) => a.id - b.id).forEach((edge, lane) => edges.push(
      route(edge, lookup.get(edge.source)!, lookup.get(edge.target)!, lane, group.length, occupied),
    ));
  }
  const left = Math.min(...occupied.map(b => b.x - b.width / 2));
  const top = Math.min(...occupied.map(b => b.y - b.height / 2));
  const width = Math.max(...occupied.map(b => b.x + b.width / 2)) - left;
  const height = Math.max(...occupied.map(b => b.y + b.height / 2)) - top;
  return { nodes, edges, left, top, width, height };
}

export function directedLayout(nodes: GraphNode[], edges: GraphEdge[]) {
  const records = new Map(nodes.map(n => [n.id, n]));
  const adjacent = new Map(nodes.map(n => [n.id, new Set<number>()]));
  const outgoing = new Map<number, GraphEdge[]>();
  for (const edge of [...edges].sort((a, b) => a.id - b.id)) {
    if (!records.has(edge.source) || !records.has(edge.target)) continue;
    adjacent.get(edge.source)!.add(edge.target);
    adjacent.get(edge.target)!.add(edge.source);
    const list = outgoing.get(edge.source) ?? [];
    list.push(edge);
    outgoing.set(edge.source, list);
  }
  const roots = [...records.keys()].sort((a, b) => adjacent.get(b)!.size - adjacent.get(a)!.size || a - b);
  const seen = new Set<number>();
  const components = [];
  let width = 0, height = 0;
  for (const root of roots) {
    if (seen.has(root)) continue;
    const component = connect(positionNodes(root, adjacent, records, seen), outgoing);
    components.push({ ...component, x: margin - component.left, y: height + margin - component.top });
    height += component.height + 2 * margin;
    width = Math.max(width, component.width + 2 * margin);
  }
  return { components, width, height };
}
