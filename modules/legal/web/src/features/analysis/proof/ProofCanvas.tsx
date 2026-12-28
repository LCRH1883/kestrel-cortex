import {
  Background,
  BackgroundVariant,
  BaseEdge,
  ConnectionMode,
  EdgeLabelRenderer,
  getSmoothStepPath,
  MarkerType,
  ReactFlow,
  ReactFlowProvider,
  useNodesInitialized,
  useNodesState,
  useReactFlow,
  type Connection,
  type Edge,
  type EdgeProps,
  type EdgeTypes,
  type NodeTypes,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { forwardRef, useEffect, useImperativeHandle, useMemo, useRef, useState, type KeyboardEvent, type MouseEvent } from "react";
import type { LayoutDirection } from "./api";
import { layoutProof, nodeSize, type LayoutMode } from "./layout";
import { edgeLine, edgeText, nodeFacts, PROOF_NODE_TYPES, type ProofFlowNode, type ProofNodeData } from "./nodes";
import type { ProofMenu } from "./proofMenus";
import type { ProofEdge, ProofNode } from "./types";
import "./proof.css";

export interface ProofCanvasHandle {
  fit: () => void;
  zoomIn: () => void;
  zoomOut: () => void;
  relayout: () => void;
  /** Every node's current top-left position; pinned = held by hand or by the saved view. */
  positions: () => { node_id: string; x: number; y: number; pinned: boolean }[];
}

interface Props {
  nodes: ProofNode[];
  edges: ProofEdge[];
  /** Any dependency loop in the response: the layout uses an acyclic copy (nothing is removed). */
  cyclic: boolean;
  direction: LayoutDirection;
  /** Positions that override the layout (saved pinned positions and nodes dragged here). */
  pinned: Record<string, { x: number; y: number }>;
  selected: string | null;
  /** Node ids named by the selected step's review prompts. */
  related: Set<string>;
  onSelect: (id: string | null) => void;
  /** A node was dragged: its position is now pinned. Only positions ever change. */
  onMove: (id: string, pos: { x: number; y: number }) => void;
  /** Show one more level of chained steps (from a collapsed step's Expand); absent at the maximum depth. */
  onExpand?: () => void;
  /** A connection drawn between two nodes. Never creates an edge here; the inspector turns it into a form. */
  onConnectRequest: (c: { source: string; target: string }) => void;
  onLayoutMode?: (mode: LayoutMode) => void;
  summary: string;
  /** Right-click menu for records and connections. */
  menu?: ProofMenu;
}

interface EdgeData extends Record<string, unknown> {
  edge: ProofEdge;
  text: string;
  dash?: string;
  width: number;
  lineClass: string;
  related: boolean;
}
type ProofFlowEdge = Edge<EdgeData>;

/** Edge with its meaning written on it (group, challenge kind, citation direction) and a line style per meaning. */
function ProofEdgeView({ id, sourceX, sourceY, targetX, targetY, sourcePosition, targetPosition, markerEnd, data, selected }: EdgeProps<ProofFlowEdge>) {
  const [path, lx, ly] = getSmoothStepPath({ sourceX, sourceY, targetX, targetY, sourcePosition, targetPosition, borderRadius: 8 });
  if (!data) return null;
  return (
    <>
      <BaseEdge
        id={id}
        path={path}
        markerEnd={markerEnd}
        className={`pf-edge ${data.lineClass}${selected ? " is-sel" : ""}`}
        style={{ strokeWidth: selected ? data.width + 1.5 : data.width, strokeDasharray: data.dash }}
        interactionWidth={14}
      />
      <EdgeLabelRenderer>
        <div
          className={`pf-elabel ${data.lineClass}${selected ? " is-sel" : ""}${data.related ? " is-related" : ""} nodrag nopan`}
          style={{ transform: `translate(-50%, -50%) translate(${lx}px, ${ly}px)` }}
        >
          {data.related && !selected ? "review · " : ""}
          {data.text}
        </div>
      </EdgeLabelRenderer>
    </>
  );
}

const EDGE_TYPES: EdgeTypes = { proof: ProofEdgeView };
const NODE_TYPES = PROOF_NODE_TYPES as NodeTypes;

/** React Flow canvas for the proof map. Layout: ELK in a worker (./layout.ts); pinned positions win. */
export const ProofCanvas = forwardRef<ProofCanvasHandle, Props>(function ProofCanvas(props, ref) {
  return (
    <ReactFlowProvider>
      <Inner {...props} ref={ref} />
    </ReactFlowProvider>
  );
});

const Inner = forwardRef<ProofCanvasHandle, Props>(function Inner(
  { nodes, edges, cyclic, direction, pinned, selected, related, onSelect, onMove, onExpand, onConnectRequest, onLayoutMode, summary, menu },
  ref,
) {
  const flow = useReactFlow<ProofFlowNode, ProofFlowEdge>();
  const [layout, setLayout] = useState<Record<string, { x: number; y: number }>>({});
  const [laidOut, setLaidOut] = useState(false);
  const [tick, setTick] = useState(0);
  const [rfNodes, setRfNodes, onNodesChange] = useNodesState<ProofFlowNode>([]);
  const pinnedRef = useRef(pinned);
  pinnedRef.current = pinned;
  const fitNext = useRef(true);

  // Lay out whenever the set of nodes/edges or the direction changes (ids sorted: same map, same layout).
  const shape = useMemo(
    () =>
      [
        direction,
        cyclic ? "c" : "",
        nodes.map((n) => `${n.id}:${nodeSize(n).h}`).sort().join(","),
        edges.map((e) => `${e.source}>${e.target}`).sort().join(","),
      ].join("|"),
    [nodes, edges, direction, cyclic],
  );
  useEffect(() => {
    let live = true;
    layoutProof(nodes, edges, direction, cyclic).then((res) => {
      if (!live) return;
      setLayout(res.positions);
      setLaidOut(true);
      fitNext.current = true;
      onLayoutMode?.(res.mode);
    });
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [shape, tick]);

  // Nodes: pinned position, else the layout's.
  useEffect(() => {
    setRfNodes(
      nodes.map((n): ProofFlowNode => {
        const data: ProofNodeData = {
          node: n,
          facts: nodeFacts(n, edges),
          size: nodeSize(n),
          direction,
          pinned: !!pinned[n.id],
          related: related.has(n.id),
          collapsed: n.kind === "inference" && (n.detail as { collapsed?: boolean } | undefined)?.collapsed === true,
          onExpand,
        };
        return {
          id: n.id,
          type: n.kind,
          position: pinned[n.id] ?? layout[n.id] ?? { x: 0, y: 0 },
          data,
          selected: n.id === selected,
          ariaLabel: `${data.facts.kind}${data.facts.id ? ` ${data.facts.id}` : ""}: ${n.label}${data.facts.flags ? `. ${data.facts.flags}` : ""}`,
        };
      }),
    );
  }, [nodes, edges, layout, pinned, selected, related, direction, onExpand, setRfNodes]);

  const rfEdges = useMemo(() => {
    const ids = new Set(nodes.map((n) => n.id));
    return edges
      .filter((e) => ids.has(e.source) && ids.has(e.target))
      .map((e): ProofFlowEdge => {
        const line = edgeLine(e);
        return {
          id: e.id,
          source: e.source,
          target: e.target,
          type: "proof",
          selected: e.id === selected,
          markerEnd: { type: MarkerType.ArrowClosed, width: 14, height: 14, color: line.className === "pf-e-chal" ? "var(--c-contradicts)" : line.className === "pf-e-concl" ? "var(--c-text)" : "var(--pf-edge-colour)" },
          data: { edge: e, text: edgeText(e), dash: line.dash, width: line.width, lineClass: line.className, related: related.has(e.id) },
          ariaLabel: `${edgeText(e)}, from ${e.source} to ${e.target}`,
        };
      });
  }, [nodes, edges, selected, related]);

  // Fit once a fresh layout has been applied and React Flow has measured the boxes. The panels may still be settling,
  // so the fit is repeated a few times — until the user pans or zooms (userMoved).
  const measured = useNodesInitialized();
  const userMoved = useRef(false);
  const fitTimers = useRef<number[]>([]);
  useEffect(() => {
    if (!laidOut || !measured || !fitNext.current || rfNodes.length === 0) return;
    fitNext.current = false;
    userMoved.current = false;
    fitTimers.current.forEach((t) => window.clearTimeout(t));
    // Not cleared when rfNodes changes (measuring updates them): only by the next layout or on unmount.
    fitTimers.current = [40, 250, 700].map((ms) =>
      window.setTimeout(() => {
        // Never open below a readable zoom: a large map opens centred and readable; "Fit" shows all of it.
        if (!userMoved.current) flow.fitView({ padding: 0.08, minZoom: 0.6, maxZoom: 1.1, duration: 0 });
      }, ms),
    );
  }, [laidOut, measured, rfNodes, flow]);
  useEffect(() => () => fitTimers.current.forEach((t) => window.clearTimeout(t)), []);

  useImperativeHandle(ref, () => ({
    fit: () => flow.fitView({ padding: 0.12, maxZoom: 1.1, duration: 200 }),
    zoomIn: () => flow.zoomIn({ duration: 150 }),
    zoomOut: () => flow.zoomOut({ duration: 150 }),
    relayout: () => setTick((t) => t + 1),
    positions: () =>
      flow.getNodes().map((n) => ({
        node_id: n.id,
        x: Math.round(n.position.x * 10) / 10,
        y: Math.round(n.position.y * 10) / 10,
        pinned: !!pinnedRef.current[n.id],
      })),
  }));

  const onConnect = (c: Connection) => {
    if (c.source && c.target) onConnectRequest({ source: c.source, target: c.target });
  };

  // Enter or Space on a focused box or line shows its details, as a click does.
  const onKeyDown = (e: KeyboardEvent<HTMLElement>) => {
    const el = e.target as HTMLElement;
    if ((e.key !== "Enter" && e.key !== " ") || !el.matches?.(".react-flow__node, .react-flow__edge")) return;
    e.preventDefault();
    if (el.dataset.id) onSelect(el.dataset.id);
  };

  return (
    <div className="pf-canvas" role="group" aria-label={summary} data-layout={laidOut ? "ready" : "pending"} onKeyDown={onKeyDown}>
      <ReactFlow<ProofFlowNode, ProofFlowEdge>
        nodes={rfNodes}
        edges={rfEdges}
        nodeTypes={NODE_TYPES}
        edgeTypes={EDGE_TYPES}
        onNodesChange={onNodesChange}
        onNodeClick={(_, n) => onSelect(n.id)}
        onEdgeClick={(_, e) => onSelect(e.id)}
        onPaneClick={() => onSelect(null)}
        onNodeContextMenu={(e, n) => menu?.bind(() => menu.menuFor(n.id)).onContextMenu(e as MouseEvent<HTMLElement>)}
        onEdgeContextMenu={(e, ed) => menu?.bind(() => menu.menuFor(ed.id)).onContextMenu(e as MouseEvent<HTMLElement>)}
        onMoveStart={(ev) => {
          if (ev) userMoved.current = true; // null = programmatic (fitView)
        }}
        onNodeDragStart={() => {
          userMoved.current = true;
        }}
        onNodeDragStop={(_, n) => onMove(n.id, { x: Math.round(n.position.x * 10) / 10, y: Math.round(n.position.y * 10) / 10 })}
        onConnect={onConnect}
        connectionMode={ConnectionMode.Loose}
        attributionPosition="top-right"
        isValidConnection={() => true}
        edgesReconnectable={false}
        nodesConnectable
        elementsSelectable
        selectNodesOnDrag={false}
        deleteKeyCode={null}
        multiSelectionKeyCode={null}
        selectionKeyCode={null}
        minZoom={0.1}
        maxZoom={2}
      >
        <Background variant={BackgroundVariant.Dots} gap={20} size={1.5} />
      </ReactFlow>
      {menu?.menu}
    </div>
  );
});
