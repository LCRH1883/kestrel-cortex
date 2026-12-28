import cytoscape, { type Core, type ElementDefinition, type LayoutOptions, type StylesheetJson } from "cytoscape";
import { forwardRef, useEffect, useImperativeHandle, useRef } from "react";
import type { GraphEdge, GraphNode, GraphPosition } from "../api";
import { groupedRecords } from "./displayFilters";
import type { MapMenu } from "./mapMenus";
import { mapLayers } from "./layers";
import { edgeText, KIND_LABEL, KIND_SHAPE } from "./model";

export interface MapCanvasHandle {
  fit: () => void;
  focus: (id: string) => void;
  zoomIn: () => void;
  zoomOut: () => void;
  relayout: () => void;
  /** Current positions of every node; pinned = moved by hand or pinned in the saved view. */
  positions: () => { node_id: string; x: number; y: number; pinned: boolean }[];
}

interface Props {
  group?: string;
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

/** A colour role's value now. Cytoscape draws on a canvas and cannot read CSS variables itself. */
function role(name: string): string {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || "gray";
}

/** Call `redraw` when the theme changes, by the setting or by the system. */
function onThemeChange(redraw: () => void): () => void {
  const watch = new MutationObserver(redraw);
  watch.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme", "class", "style"] });
  const system = window.matchMedia("(prefers-color-scheme: dark)");
  system.addEventListener("change", redraw);
  return () => {
    watch.disconnect();
    system.removeEventListener("change", redraw);
  };
}

function style(): StylesheetJson {
  const text = role("--c-text");
  const text2 = role("--c-text-2");
  const line = role("--c-line-strong");
  const accent = role("--c-accent");
  const selected = role("--c-selected");
  const centre = role("--c-centre");
  const font = "Inter Variable, Inter, system-ui, sans-serif";
  return [
    {
      // A card with its kind and name inside.
      selector: "node",
      style: {
        shape: "data(shape)" as never,
        label: "data(text)",
        "font-family": font,
        "font-size": 12,
        "line-height": 1.3,
        color: text,
        "text-wrap": "wrap",
        "text-max-width": "158px",
        "text-valign": "center",
        "text-halign": "center",
        width: 184,
        height: "data(height)" as never,
        "background-color": centre,
        "border-width": 1.5,
        "border-color": line,
      },
    },
    { selector: "node[kind = 'event']", style: { "corner-radius": "24px" } as never },
    { selector: "node[kind = 'claim'], node[kind = 'party'], node[kind = 'use'], node[kind = 'anchor']", style: { width: 208 } },
    { selector: "node[?root]", style: { "border-width": 5, "border-style": "double", "border-color": text2 } },
    {
      selector: "edge",
      style: {
        width: 1.5,
        "curve-style": "bezier",
        "control-point-step-size": 56,
        "line-color": text2,
        "target-arrow-color": text2,
        "target-arrow-shape": "triangle",
        "arrow-scale": 1,
        label: "data(text)",
        "font-family": font,
        "font-size": 12,
        color: text2,
        "text-background-color": centre,
        "text-background-opacity": 1,
        "text-background-shape": "roundrectangle",
        "text-background-padding": "3px",
        "text-border-width": 1,
        "text-border-color": line,
        "text-border-opacity": 1,
      },
    },
    { selector: "edge[review = 'proposed']", style: { "line-style": "dashed", "line-dash-pattern": [6, 4] } },
    { selector: "edge[review = 'rejected']", style: { "line-style": "dotted" } },
    { selector: "edge[?disputed]", style: { "font-weight": 600 } },
    { selector: ".path", style: { "border-width": 3, "border-color": accent } },
    { selector: "edge.path", style: { width: 3, "line-color": accent, "target-arrow-color": accent, color: accent } },
    { selector: ".faded", style: { opacity: 0.35 } },
    { selector: "node.sel", style: { "background-color": selected, "border-color": accent, "border-width": 3, "font-weight": 600 } },
    {
      selector: "edge.sel",
      style: {
        width: 3, "line-color": accent, "target-arrow-color": accent, "font-weight": 600, color: accent,
        "text-background-color": selected, "text-border-color": accent,
      },
    },
  ];
}

function nodeData(n: GraphNode, showCases: boolean) {
  const cases = showCases && n.cases.length ? `\n${n.cases.join(" · ")}` : "";
  const label = n.label.length > 52 ? `${n.label.slice(0, 49).trimEnd()}…` : n.label;
  const text = `${KIND_LABEL[n.kind] ?? n.kind}${n.root ? " · start" : ""}\n${label}${cases}`;
  const lines = 1 + Math.ceil(label.length / 26) + (cases ? 1 : 0);
  return { id: n.id, kind: n.kind, shape: KIND_SHAPE[n.kind] ?? "round-rectangle", root: !!n.root, text, height: 18 + lines * 16 };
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
  const all = cy.elements().boundingBox();
  if (!all.w || !all.h) return;
  // The key along the bottom covers the canvas: leave it room.
  const [side, top, bottom] = [30, 30, 70];
  const room = { w: cy.width() - side * 2, h: cy.height() - top - bottom };
  const zoom = Math.max(cy.minZoom(), Math.min(1.2, room.w / all.w, room.h / all.h));
  cy.viewport({
    zoom,
    pan: {
      x: side + room.w / 2 - (all.x1 + all.w / 2) * zoom,
      y: top + room.h / 2 - (all.y1 + all.h / 2) * zoom,
    },
  });
}

const COSE: LayoutOptions = {
  name: "cose",
  animate: false,
  randomize: false,
  nodeDimensionsIncludeLabels: true,
  idealEdgeLength: () => 130,
  nodeRepulsion: () => 40000,
  nodeOverlap: 40,
  padding: 30,
} as LayoutOptions;

/** The Cytoscape map. Single click selects; layout is cose with hand-placed nodes held still. */
export const MapCanvas = forwardRef<MapCanvasHandle, Props>(function MapCanvas(
  { group, nodes, edges, positions, pinned, selected, path, showCases, onSelect, onMove, summary, menu },
  ref,
) {
  const box = useRef<HTMLDivElement>(null);
  const cyRef = useRef<Core | null>(null);
  const pinnedRef = useRef(pinned);
  pinnedRef.current = pinned;
  const lastSaved = useRef("");
  const lastGroup = useRef(group);
  const handlers = useRef({ onSelect, onMove });
  handlers.current = { onSelect, onMove };
  /** The record or connection under the last right-click (Cytoscape reports it before the browser's contextmenu). */
  const pointed = useRef<string | undefined>(undefined);

  function runLayout(randomize = false) {
    const cy = cyRef.current;
    if (!cy || cy.nodes().length === 0) return;
    const held = cy.nodes().filter((n) => pinnedRef.current.has(n.id()));
    held.lock();
    if (group) {
      const lanes = groupedRecords(nodes, edges, group);
      let top = 0;
      cy.batch(() => {
        for (const [name, records] of lanes) {
          const columns = Math.ceil(Math.sqrt(records.length));
          records.forEach((node, index) => {
            const element = cy.getElementById(node.id);
            const { text: label, height } = nodeData(node, showCases);
            element.data({ text: name ? `${label}\n${name}` : label, height: height + (name ? 16 : 0) });
            if (!element.locked()) element.position({ x: index % columns * 230, y: top + Math.floor(index / columns) * 120 });
          });
          top += Math.ceil(records.length / columns) * 120 + 80;
        }
      });
      held.unlock();
      fitAll(cy);
      return;
    }
    const rows = randomize ? undefined : mapLayers(nodes, edges);
    if (rows) {
      cy.batch(() => rows.forEach((row, y) => row.forEach((id, x) => {
        const element = cy.getElementById(id);
        // Every other row stands half a place aside, so lines pass between records instead of through them.
        const aside = y > 1 && rows[y - 1].length % 2 === row.length % 2 ? 85 : 0;
        if (!element.locked()) element.position({ x: (x - (row.length - 1) / 2) * 320 + (y % 2 ? aside : -aside), y: y * 160 });
      })));
      held.unlock();
      fitAll(cy);
      return;
    }
    // Force-directed layout blocks the main thread on large expanded neighbourhoods.
    const layout = cy.nodes().length > 200
      ? cy.layout({ name: "grid", animate: false, avoidOverlap: true, nodeDimensionsIncludeLabels: true })
      : cy.layout({ ...COSE, randomize } as LayoutOptions);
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
    const stopTheme = onThemeChange(() => cy.style(style()));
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
      stopTheme();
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
    // Only previously rendered neighbours have positions at this point in the batch.
    const neighbours = new Map<string, { x: number; y: number }>();
    for (const edge of edges) {
      for (const [id, other] of [[edge.source, edge.target], [edge.target, edge.source]]) {
        if (neighbours.has(id)) continue;
        const existing = cy.getElementById(other);
        if (existing.nonempty()) neighbours.set(id, existing.position());
      }
    }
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
        const p = neighbours.get(n.id) ?? { x: 0, y: 0 };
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
    const groupChanged = lastGroup.current !== group;
    lastGroup.current = group;
    if (unplaced || groupChanged || group) runLayout(false);
    else if (added.length || moved) fitAll(cy);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [nodes, edges, positions, showCases, group]);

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
    focus: (id) => {
      const cy = cyRef.current;
      const node = cy?.getElementById(id);
      if (node?.nonempty()) cy?.center(node);
    },
    zoomIn: () => zoomBy(cyRef.current, 1.25),
    zoomOut: () => zoomBy(cyRef.current, 0.8),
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

/** Zoom about the middle of the canvas (the controls in its corner; the wheel zooms about the pointer). */
function zoomBy(cy: Core | null, factor: number) {
  if (!cy) return;
  const level = Math.min(cy.maxZoom(), Math.max(cy.minZoom(), cy.zoom() * factor));
  cy.zoom({ level, renderedPosition: { x: cy.width() / 2, y: cy.height() / 2 } });
}
