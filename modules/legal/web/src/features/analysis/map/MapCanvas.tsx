import cytoscape, { type Core, type ElementDefinition, type LayoutOptions, type StylesheetJson } from "cytoscape";
import { forwardRef, useEffect, useImperativeHandle, useRef } from "react";
import type { GraphEdge, GraphNode, GraphPosition } from "../api";
import type { MapMenu } from "./mapMenus";
import { edgeText, KIND_SHAPE } from "./model";

export interface MapCanvasHandle {
  fit: () => void;
  relayout: () => void;
  /** Current positions of every node; pinned = moved by hand or pinned in the saved view. */
  positions: () => { node_id: string; x: number; y: number; pinned: boolean }[];
}

interface Props {
  nodes: GraphNode[];
  edges: GraphEdge[];
  /** Saved positions (from a view); applied when a node first appears. */
  positions: Record<string, GraphPosition>;
  /** Nodes held still by layouts (moved by hand or pinned in the saved view). */
  pinned: Set<string>;
  selected?: string;
  /** Node and edge ids on the highlighted path. */
  path: Set<string>;
  /** Show case tags (C1, C2) in node labels. */
  showCases: boolean;
  onSelect: (id: string | undefined) => void;
  /** A node was dragged (its position is now pinned). */
  onMove?: (id: string) => void;
  summary: string;
  /** The map's context menu: right-click a record or connection. */
  menu?: MapMenu;
}

function token(name: string, fallback: string): string {
  if (typeof window === "undefined") return fallback;
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || fallback;
}

function style(): StylesheetJson {
  const text = token("--c-text", "#1c1e21");
  const text2 = token("--c-text-2", "#4b5058");
  const line = token("--c-line-strong", "#d8d6d0");
  const accent = token("--c-accent", "#2f5d8a");
  const paper = token("--c-paper", "#fbfaf6");
  const selected = token("--c-selected", "#e7eef7");
  const centre = token("--c-centre", "#ffffff");
  const font = "Inter Variable, Inter, system-ui, sans-serif";
  return [
    {
      selector: "node",
      style: {
        shape: "data(shape)" as never,
        label: "data(text)",
        "font-family": font,
        "font-size": 12,
        color: text,
        "text-wrap": "wrap",
        "text-max-width": "150px",
        "text-valign": "bottom",
        "text-margin-y": 4,
        width: 30,
        height: 30,
        "background-color": paper,
        "border-width": 1.5,
        "border-color": text2,
      },
    },
    { selector: "node[?root]", style: { "border-width": 3, "border-style": "double", width: 36, height: 36 } },
    { selector: "node[kind = 'incident']", style: { width: 44, height: 30 } },
    { selector: "node[kind = 'pin']", style: { width: 26, height: 26 } },
    {
      selector: "edge",
      style: {
        width: 1.5,
        "curve-style": "bezier",
        "line-color": text2,
        "target-arrow-color": text2,
        "target-arrow-shape": "triangle",
        "arrow-scale": 0.9,
        label: "data(text)",
        "font-family": font,
        "font-size": 12,
        color: text2,
        "text-rotation": "autorotate",
        "text-background-color": centre,
        "text-background-opacity": 0.85,
        "text-background-padding": "1px",
      },
    },
    { selector: "edge[review = 'proposed']", style: { "line-style": "dashed", "line-dash-pattern": [6, 4] } },
    { selector: "edge[review = 'rejected']", style: { "line-style": "dotted", "line-color": line, "target-arrow-color": line } },
    { selector: "edge[?disputed]", style: { "font-weight": 600 } },
    { selector: ".path", style: { "border-width": 4, "border-color": accent } },
    { selector: "edge.path", style: { width: 4, "line-color": accent, "target-arrow-color": accent, color: accent } },
    { selector: ".faded", style: { opacity: 0.35 } },
    {
      selector: "node.sel",
      style: { "background-color": selected, "border-color": accent, "border-width": 4, "font-weight": 600 },
    },
    { selector: "edge.sel", style: { width: 4, "line-color": accent, "target-arrow-color": accent, "font-weight": 600 } },
  ];
}

function nodeData(n: GraphNode, showCases: boolean) {
  const cases = showCases && n.cases.length ? `\n${n.cases.join(" · ")}` : "";
  const label = n.label.length > 60 ? `${n.label.slice(0, 57)}…` : n.label;
  return { id: n.id, kind: n.kind, shape: KIND_SHAPE[n.kind] ?? "ellipse", root: !!n.root, text: `${label}${cases}` };
}

function edgeData(e: GraphEdge) {
  return {
    id: e.id,
    source: e.source,
    target: e.target,
    review: e.review_status ?? "none",
    disputed: e.dispute_state === "disputed",
    text: edgeText(e),
  };
}

/** Fit everything, without blowing a small map up past a readable zoom. */
function fitAll(cy: Core) {
  if (cy.width() === 0 || cy.height() === 0) return;
  cy.fit(undefined, 30);
  if (cy.zoom() > 1.4) {
    cy.zoom(1.4);
    cy.center();
  }
}

const COSE: LayoutOptions = {
  name: "cose",
  animate: false,
  randomize: false,
  nodeDimensionsIncludeLabels: true,
  idealEdgeLength: () => 110,
  nodeRepulsion: () => 9000,
  padding: 30,
} as LayoutOptions;

/** The Cytoscape map. Single click selects; layout is cose with hand-placed nodes held still. */
export const MapCanvas = forwardRef<MapCanvasHandle, Props>(function MapCanvas(
  { nodes, edges, positions, pinned, selected, path, showCases, onSelect, onMove, summary, menu },
  ref,
) {
  const box = useRef<HTMLDivElement>(null);
  const cyRef = useRef<Core | null>(null);
  const pinnedRef = useRef(pinned);
  pinnedRef.current = pinned;
  const lastSaved = useRef("");
  const handlers = useRef({ onSelect, onMove });
  handlers.current = { onSelect, onMove };
  /** The record or connection under the last right-click (Cytoscape reports it before the browser's contextmenu). */
  const pointed = useRef<string | undefined>(undefined);

  function runLayout(randomize = false) {
    const cy = cyRef.current;
    if (!cy || cy.nodes().length === 0) return;
    const held = cy.nodes().filter((n) => pinnedRef.current.has(n.id()));
    held.lock();
    const layout = cy.layout({ ...COSE, randomize } as LayoutOptions);
    layout.one("layoutstop", () => {
      held.unlock();
      fitAll(cy);
    });
    layout.run();
  }

  useEffect(() => {
    const cy = cytoscape({
      container: box.current,
      style: style(),
      autounselectify: true,
      boxSelectionEnabled: false,
      wheelSensitivity: 0.3,
      minZoom: 0.15,
      maxZoom: 3,
    });
    cy.on("tap", "node, edge", (ev) => handlers.current.onSelect(ev.target.id()));
    cy.on("tap", (ev) => {
      if (ev.target === cy) handlers.current.onSelect(undefined);
    });
    cy.on("cxttapstart", (ev) => {
      pointed.current = ev.target === cy ? undefined : ev.target.id();
      if (pointed.current) handlers.current.onSelect(pointed.current);
    });
    cy.on("dragfree", "node", (ev) => {
      handlers.current.onMove?.(ev.target.id());
    });
    cyRef.current = cy;
    // Panels resize and the map may be hidden behind the table: keep the canvas size right.
    let wasEmpty = true;
    const ro = new ResizeObserver(() => {
      cy.resize();
      const empty = cy.width() === 0 || cy.height() === 0;
      // Shown again after the table (or first sized): fit what was laid out while hidden.
      if (wasEmpty && !empty) fitAll(cy);
      wasEmpty = empty;
    });
    if (box.current) ro.observe(box.current);
    return () => {
      ro.disconnect();
      cy.destroy();
      cyRef.current = null;
    };
  }, []);

  // Sync elements: keep existing nodes where they are, place new ones near a neighbour, then lay out.
  useEffect(() => {
    const cy = cyRef.current;
    if (!cy) return;
    const nodeIds = new Set(nodes.map((n) => n.id));
    const edgeIds = new Set(edges.map((e) => e.id));
    cy.batch(() => {
      cy.elements().forEach((el) => {
        if (!(el.isNode() ? nodeIds : edgeIds).has(el.id())) cy.remove(el);
      });
    });
    const added: ElementDefinition[] = [];
    let unplaced = 0;
    for (const n of nodes) {
      const existing = cy.getElementById(n.id);
      if (existing.nonempty()) {
        existing.data(nodeData(n, showCases));
        continue;
      }
      const saved = positions[n.id];
      if (saved) {
        added.push({ group: "nodes", data: nodeData(n, showCases), position: { x: saved.x, y: saved.y } });
      } else {
        unplaced++;
        const neighbour = edges
          .filter((e) => e.source === n.id || e.target === n.id)
          .map((e) => cy.getElementById(e.source === n.id ? e.target : e.source))
          .find((el) => el.nonempty());
        const p = neighbour ? neighbour.position() : { x: 0, y: 0 };
        added.push({
          group: "nodes",
          data: nodeData(n, showCases),
          position: { x: p.x + (Math.random() - 0.5) * 120, y: p.y + (Math.random() - 0.5) * 120 },
        });
      }
    }
    for (const e of edges) {
      const existing = cy.getElementById(e.id);
      if (existing.nonempty()) existing.data(edgeData(e));
      else if (nodeIds.has(e.source) && nodeIds.has(e.target)) added.push({ group: "edges", data: edgeData(e) });
    }
    if (added.length) cy.add(added);
    // Saved positions that arrive (or change) after their nodes are drawn: apply them once.
    const savedKey = JSON.stringify(positions);
    let moved = false;
    if (savedKey !== lastSaved.current) {
      lastSaved.current = savedKey;
      for (const [id, pos] of Object.entries(positions)) {
        const el = cy.getElementById(id);
        if (el.nonempty()) {
          el.position({ x: pos.x, y: pos.y });
          moved = true;
        }
      }
    }
    if (unplaced) runLayout(false);
    else if (added.length || moved) fitAll(cy);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [nodes, edges, positions, showCases]);

  useEffect(() => {
    const cy = cyRef.current;
    if (!cy) return;
    cy.batch(() => {
      cy.elements().removeClass("sel path faded");
      if (selected) cy.getElementById(selected).addClass("sel");
      if (path.size) {
        cy.elements().forEach((el) => {
          el.addClass(path.has(el.id()) ? "path" : "faded");
        });
      }
    });
  }, [selected, path, nodes, edges]);

  useImperativeHandle(ref, () => ({
    fit: () => cyRef.current && fitAll(cyRef.current),
    relayout: () => runLayout(true),
    positions: () =>
      cyRef.current
        ? cyRef.current.nodes().map((n) => ({
            node_id: n.id(),
            x: Math.round(n.position().x * 10) / 10,
            y: Math.round(n.position().y * 10) / 10,
            pinned: pinnedRef.current.has(n.id()),
          }))
        : [],
  }));

  const bound = menu?.bind(() => (pointed.current ? menu.menuFor(pointed.current) : []));
  return <div ref={box} className="mp-canvas" role="img" aria-label={summary} onContextMenu={bound?.onContextMenu} />;
});
