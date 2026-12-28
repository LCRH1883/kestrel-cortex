// Proof map layout: ELK `layered` in a web worker (./elk.worker.ts), deterministic, with a fallback.
//
// - Determinism: nodes and edges are sorted by id before they are handed to ELK, ELK is told to respect that model
//   order, and the random seed is fixed. The same map therefore always lays out the same way.
// - Cycles: ELK's layered algorithm needs an acyclic graph. When the response lists dependency loops (or the edges
//   contain one), a COPY of the graph is given to ELK with the loop-closing edges reversed (found by a depth-first
//   search in id order). The display keeps every edge as recorded; nothing is removed. The page says the layout is
//   simplified.
// - Fallback: if the worker cannot start, errors, or takes longer than LAYOUT_TIMEOUT_MS, a simple layered layout
//   (longest-path layers of the same acyclic copy, ordered by id) is computed on the main thread.
// - Pinned positions are applied by the canvas on top of whatever this returns.

import type { ElkExtendedEdge, ElkNode } from "elkjs/lib/elk-api";
import type { LayoutDirection } from "./api";
import type { ProofEdge, ProofNode } from "./types";

export type LayoutMode = "elk" | "elk-acyclic-copy" | "fallback";

export interface LayoutResult {
  positions: Record<string, { x: number; y: number }>;
  mode: LayoutMode;
}

/** Spacing, recorded here so it is one decision: room between layers leaves space for edge labels. */
export const SPACING = {
  nodeNode: 36, // between boxes in the same layer
  betweenLayers: 84, // between layers (edge labels sit here)
  edgeNode: 20,
  edgeEdge: 12,
  padding: 24,
};

export const LAYOUT_TIMEOUT_MS = 10000;

export function elkOptions(direction: LayoutDirection): Record<string, string> {
  return {
    "elk.algorithm": "layered",
    "elk.direction": direction,
    "elk.edgeRouting": "ORTHOGONAL",
    "elk.randomSeed": "1",
    "elk.spacing.nodeNode": String(SPACING.nodeNode),
    "elk.layered.spacing.nodeNodeBetweenLayers": String(SPACING.betweenLayers),
    "elk.spacing.edgeNode": String(SPACING.edgeNode),
    "elk.spacing.edgeEdge": String(SPACING.edgeEdge),
    "elk.layered.spacing.edgeNodeBetweenLayers": String(SPACING.edgeNode),
    "elk.layered.nodePlacement.strategy": "NETWORK_SIMPLEX",
    "elk.layered.considerModelOrder.strategy": "NODES_AND_EDGES",
    "elk.layered.crossingMinimization.forceNodeModelOrder": "false",
    "elk.separateConnectedComponents": "true",
    "elk.padding": `[top=${SPACING.padding},left=${SPACING.padding},bottom=${SPACING.padding},right=${SPACING.padding}]`,
  };
}

// ---------------------------------------------------------------- node sizes

const WIDTH: Partial<Record<ProofNode["kind"], number>> = { inference: 236, claim: 236, element: 220, relief: 236, ruling: 260 };
const LINE = 18;
const MAX_LABEL_LINES = 3;

/** Box size per node, deterministic from its content (the box draws at exactly this size). */
export function nodeSize(n: ProofNode): { w: number; h: number } {
  const w = WIDTH[n.kind] ?? 208;
  // Reserve the CSS line clamp: proportional fonts and word breaks can wrap short labels.
  let h = 10 + 16 + 2 + MAX_LABEL_LINES * LINE; // padding, header line, label
  if (n.sublabel || n.proponent || n.kind === "inference") h += 16; // meta line
  if (n.kind === "relief" || n.kind === "ruling") h += 34; // a second meta line and "Open record"
  if (n.flags.length) h += 22; // "Review: N prompts"
  return { w, h: h + 8 };
}

// ---------------------------------------------------------------- cycles

/** Edges that close a loop, found by depth-first search in id order (deterministic). Self-loops included. */
export function loopClosingEdges(nodeIds: string[], edges: { id: string; source: string; target: string }[]): Set<string> {
  const out = new Map<string, { id: string; target: string }[]>();
  for (const e of edges) {
    if (!out.has(e.source)) out.set(e.source, []);
    out.get(e.source)!.push({ id: e.id, target: e.target });
  }
  const state = new Map<string, 1 | 2>(); // 1 = on stack, 2 = done
  const back = new Set<string>();
  for (const start of nodeIds) {
    if (state.has(start)) continue;
    const stack: { node: string; i: number }[] = [{ node: start, i: 0 }];
    state.set(start, 1);
    while (stack.length) {
      const top = stack[stack.length - 1];
      const next = out.get(top.node)?.[top.i++];
      if (!next) {
        state.set(top.node, 2);
        stack.pop();
        continue;
      }
      const s = state.get(next.target);
      if (s === 1) back.add(next.id);
      else if (s === undefined) {
        state.set(next.target, 1);
        stack.push({ node: next.target, i: 0 });
      }
    }
  }
  return back;
}

// ---------------------------------------------------------------- worker

type Pending = { resolve: (p: LayoutResult["positions"]) => void; reject: (e: Error) => void; timer: number };
let worker: Worker | null | undefined; // undefined: not tried yet; null: unavailable
let seq = 0;
const pending = new Map<number, Pending>();

function failAll(reason: string) {
  for (const [id, p] of pending) {
    clearTimeout(p.timer);
    p.reject(new Error(reason));
    pending.delete(id);
  }
}

function elkWorker(): Worker | null {
  if (worker !== undefined) return worker;
  try {
    const w = new Worker(new URL("./elk.worker.ts", import.meta.url), { type: "module", name: "proof-layout" });
    w.onmessage = (ev: MessageEvent<{ id: number; ok: boolean; positions?: LayoutResult["positions"]; error?: string }>) => {
      const p = pending.get(ev.data.id);
      if (!p) return;
      pending.delete(ev.data.id);
      clearTimeout(p.timer);
      if (ev.data.ok && ev.data.positions) p.resolve(ev.data.positions);
      else p.reject(new Error(ev.data.error ?? "Layout failed."));
    };
    w.onerror = () => {
      failAll("The layout worker stopped.");
      w.terminate();
      worker = null;
    };
    worker = w;
  } catch {
    worker = null;
  }
  return worker;
}

function runElk(graph: ElkNode): Promise<LayoutResult["positions"]> {
  const w = elkWorker();
  if (!w) return Promise.reject(new Error("Web workers are not available."));
  const id = ++seq;
  return new Promise((resolve, reject) => {
    const timer = window.setTimeout(() => {
      pending.delete(id);
      reject(new Error("Layout took too long."));
    }, LAYOUT_TIMEOUT_MS);
    pending.set(id, { resolve, reject, timer });
    w.postMessage({ id, graph });
  });
}

// ---------------------------------------------------------------- layout

const byId = <T extends { id: string }>(a: T, b: T) => (a.id < b.id ? -1 : a.id > b.id ? 1 : 0);

/** Lay out the map. `cyclic` comes from the response's `cycles`; loops are also detected here. */
export async function layoutProof(
  nodes: ProofNode[],
  edges: ProofEdge[],
  direction: LayoutDirection,
  cyclic: boolean,
): Promise<LayoutResult> {
  const sortedNodes = [...nodes].sort(byId);
  const ids = new Set(sortedNodes.map((n) => n.id));
  const sortedEdges = edges.filter((e) => ids.has(e.source) && ids.has(e.target)).sort(byId);
  const back = loopClosingEdges(
    sortedNodes.map((n) => n.id),
    sortedEdges,
  );
  // The acyclic COPY used only for placing boxes: loop-closing edges reversed, self-loops left out.
  const copy = sortedEdges
    .filter((e) => e.source !== e.target)
    .map((e) => (back.has(e.id) ? { id: e.id, source: e.target, target: e.source } : { id: e.id, source: e.source, target: e.target }));
  const simplified = cyclic || back.size > 0;
  const sizes = new Map(sortedNodes.map((n) => [n.id, nodeSize(n)]));

  const graph: ElkNode = {
    id: "proof-root",
    layoutOptions: elkOptions(direction),
    children: sortedNodes.map((n) => ({ id: n.id, width: sizes.get(n.id)!.w, height: sizes.get(n.id)!.h })),
    edges: copy.map((e): ElkExtendedEdge => ({ id: e.id, sources: [e.source], targets: [e.target] })),
  };
  try {
    const positions = await runElk(graph);
    return { positions, mode: simplified ? "elk-acyclic-copy" : "elk" };
  } catch {
    return { positions: layeredFallback(sortedNodes.map((n) => n.id), copy, sizes, direction), mode: "fallback" };
  }
}

/** Longest-path layers over the acyclic copy, boxes in id order within a layer, each layer centred. */
export function layeredFallback(
  ids: string[],
  edges: { source: string; target: string }[],
  sizes: Map<string, { w: number; h: number }>,
  direction: LayoutDirection,
): LayoutResult["positions"] {
  const indeg = new Map(ids.map((id) => [id, 0]));
  const out = new Map<string, string[]>();
  for (const e of edges) {
    indeg.set(e.target, (indeg.get(e.target) ?? 0) + 1);
    if (!out.has(e.source)) out.set(e.source, []);
    out.get(e.source)!.push(e.target);
  }
  const layer = new Map(ids.map((id) => [id, 0]));
  const queue = ids.filter((id) => indeg.get(id) === 0);
  const seen = new Set<string>();
  while (queue.length) {
    const id = queue.shift()!;
    seen.add(id);
    for (const t of out.get(id) ?? []) {
      layer.set(t, Math.max(layer.get(t) ?? 0, (layer.get(id) ?? 0) + 1));
      indeg.set(t, (indeg.get(t) ?? 1) - 1);
      if (indeg.get(t) === 0) queue.push(t);
    }
  }
  const layers: string[][] = [];
  for (const id of ids) {
    const l = seen.has(id) ? (layer.get(id) ?? 0) : 0;
    (layers[l] ??= []).push(id);
  }
  const down = direction === "DOWN";
  const positions: LayoutResult["positions"] = {};
  let main = SPACING.padding;
  const extents = layers.map((ls) =>
    (ls ?? []).reduce((sum, id) => sum + (down ? sizes.get(id)!.w : sizes.get(id)!.h) + SPACING.nodeNode, -SPACING.nodeNode),
  );
  const widest = Math.max(0, ...extents);
  layers.forEach((ls, i) => {
    if (!ls) return;
    let cross = SPACING.padding + (widest - extents[i]) / 2;
    let depth = 0;
    for (const id of ls) {
      const s = sizes.get(id)!;
      positions[id] = down ? { x: cross, y: main } : { x: main, y: cross };
      cross += (down ? s.w : s.h) + SPACING.nodeNode;
      depth = Math.max(depth, down ? s.h : s.w);
    }
    main += depth + SPACING.betweenLayers;
  });
  return positions;
}
