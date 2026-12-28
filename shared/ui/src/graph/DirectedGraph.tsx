import { useId, useLayoutEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { directedLayout, nodeHeight, nodeWidth, type GraphEdge, type GraphNode, type PlacedEdge, type PlacedNode } from "./directedLayout";
import "./directedGraph.css";

function NodeLink({ node }: { node: PlacedNode }) {
  return <Link to={node.href} className="directed-graph-node" data-node-id={node.id}
    aria-label={`${node.label} (#${node.id})`} tabIndex={0}>
    <title>{node.label} (#{node.id})</title>
    <rect x={node.x - nodeWidth / 2} y={node.y - nodeHeight / 2} width={nodeWidth} height={nodeHeight} rx={8} />
    <foreignObject x={node.x - nodeWidth / 2 + 8} y={node.y - 20} width={nodeWidth - 16} height={40}>
      <div className="directed-graph-caption"><strong>{node.label}</strong><span>#{node.id}</span></div>
    </foreignObject>
  </Link>;
}

function EdgeLink({ edge, selected, marker }: { edge: PlacedEdge; selected: boolean; marker: string }) {
  const name = `${edge.sourceLabel} → ${edge.label} → ${edge.targetLabel} (#${edge.id})`;
  return <Link to={edge.href} className="directed-graph-edge" data-edge-id={edge.id} aria-label={name}
    aria-current={selected ? "true" : undefined} tabIndex={0}>
    <title>{name}{edge.annotation ? " · " + edge.annotation : ""}</title>
    <path d={edge.path} className="directed-graph-hit" />
    <path d={edge.path} className="directed-graph-line" markerEnd={`url(#${marker})`} />
    <rect className="directed-graph-label" x={edge.x - edge.width / 2} y={edge.y - edge.height / 2}
      width={edge.width} height={edge.height} rx={6} />
    <foreignObject x={edge.x - edge.width / 2 + 4} y={edge.y - edge.height / 2} width={edge.width - 8} height={edge.height}>
      <div className="directed-graph-caption"><strong>{selected && "✓ "}{edge.label}</strong>
        {edge.annotation && <span>{edge.annotation}</span>}</div>
    </foreignObject>
  </Link>;
}

export function DirectedGraph({ nodes, edges, selectedEdge, ariaLabel = "Directed graph" }: {
  nodes: GraphNode[]; edges: GraphEdge[]; selectedEdge?: number; ariaLabel?: string;
}) {
  const drawing = useMemo(() => directedLayout(nodes, edges), [nodes, edges]);
  const region = useRef<HTMLDivElement>(null);
  const [zoom, setZoom] = useState(1);
  const marker = "graph-arrow-" + useId().replace(/[^\w-]/g, "");
  useLayoutEffect(() => {
    const viewport = region.current;
    if (!viewport || selectedEdge === undefined) return;
    const label = viewport.querySelector(`[data-edge-id="${selectedEdge}"] .directed-graph-label`)?.getBoundingClientRect();
    if (!label) return;
    const bounds = viewport.getBoundingClientRect();
    const left = label.left < bounds.left || label.right > bounds.right ? (label.left + label.right - bounds.left - bounds.right) / 2 : 0;
    const top = label.top < bounds.top || label.bottom > bounds.bottom ? (label.top + label.bottom - bounds.top - bounds.bottom) / 2 : 0;
    if (left || top) viewport.scrollBy(left, top);
  }, [drawing, selectedEdge, zoom]);
  function fit() {
    const element = region.current;
    if (!element || !drawing.width || !drawing.height) return;
    setZoom(Math.min(1, element.clientWidth / drawing.width, element.clientHeight / drawing.height));
    element.scrollTo(0, 0);
  }
  if (!drawing.components.length) return null;
  return <div className="directed-graph">
    <div className="directed-graph-tools" role="group" aria-label="Graph zoom">
      <button type="button" onClick={() => setZoom(z => Math.max(0.1, z / 1.25))} disabled={zoom <= 0.1} aria-label="Zoom out">−</button>
      <span aria-live="polite">{Math.round(zoom * 100)}%</span>
      <button type="button" onClick={() => setZoom(z => Math.min(2.5, z * 1.25))} disabled={zoom >= 2.5} aria-label="Zoom in">+</button>
      <button type="button" onClick={fit}>Fit to view</button>
    </div>
    <div className="directed-graph-viewport" role="region" aria-label={ariaLabel} ref={region} tabIndex={0}>
      <div className="directed-graph-surface"><svg width={drawing.width * zoom} height={drawing.height * zoom} viewBox={`0 0 ${drawing.width} ${drawing.height}`}
        role="group" aria-label="Nodes and connections">
        <defs>{[marker, marker + "-selected"].map((arrow, i) =>
          <marker key={arrow} id={arrow} viewBox="0 0 10 8" refX="9" refY="4" orient="auto" markerWidth="10" markerHeight="8" markerUnits="userSpaceOnUse">
            <path d="M 0 0 L 10 4 L 0 8 z" fill={i ? "var(--c-accent)" : "var(--c-text-3)"} />
          </marker>)}</defs>
        {drawing.components.map(component => <g key={component.nodes[0].id} transform={`translate(${component.x} ${component.y})`}>
          {component.edges.map(edge => <EdgeLink key={edge.id} edge={edge} selected={edge.id === selectedEdge}
            marker={edge.id === selectedEdge ? marker + "-selected" : marker} />)}
          {component.nodes.map(node => <NodeLink key={node.id} node={node} />)}
        </g>)}
      </svg></div>
    </div>
  </div>;
}
