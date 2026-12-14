import { Handle, Position, type Node, type NodeProps } from "@xyflow/react";
import type { ReactNode } from "react";
import type { LayoutDirection } from "../api";
import type { ProofNode } from "../types";
import type { NodeFacts } from "./words";

/** Data carried by every proof-map node on the React Flow canvas. */
export interface ProofNodeData extends Record<string, unknown> {
  node: ProofNode;
  facts: NodeFacts;
  size: { w: number; h: number };
  direction: LayoutDirection;
  pinned: boolean;
  /** Named by the selected step's review prompts. */
  related: boolean;
  /** A premise step just past the chain depth (detail.collapsed): its own premises are not drawn. */
  collapsed: boolean;
  /** Show one more level of chained steps (depth + 1); absent at the maximum depth. */
  onExpand?: () => void;
}

export type ProofFlowNode = Node<ProofNodeData>;
export type ProofNodeProps = NodeProps<ProofFlowNode>;

/** The diagram box shared by every kind: a header line in words (kind, id, tags), the label, a meta line and the
 * review-prompt badge. `shape` selects the kind's outline in proof.css. One handle on each side of the layer axis;
 * the canvas runs in loose connection mode, so a drag may start from either. */
export function ProofNodeBox({
  data,
  selected,
  shape,
  header,
  meta,
}: {
  data: ProofNodeData;
  selected?: boolean;
  shape: string;
  header?: ReactNode;
  meta?: ReactNode;
}) {
  const { node, facts, size, direction, pinned, related } = data;
  const down = direction === "DOWN";
  // Labels may start with the local id the header already shows ("I1 Approval …").
  const label = facts.id && node.label.startsWith(`${facts.id} `) ? node.label.slice(facts.id.length + 1) : node.label;
  const cls = ["pf-node", `pf-${shape}`, selected && "is-sel", related && "is-related", node.flags.length > 0 && "is-flagged"]
    .filter(Boolean)
    .join(" ");
  const title = [
    `${facts.kind}${facts.id ? ` ${facts.id}` : ""}: ${node.label}`,
    ...node.flags.map((f) => `Review prompt: ${f.text}`),
  ].join("\n");
  return (
    <div className={cls} style={{ width: size.w, height: size.h }} title={title}>
      <Handle type="target" position={down ? Position.Top : Position.Left} className="pf-handle" />
      <div className="pf-head">
        {header ?? (
          <>
            <span className="pf-kind">{facts.kind}</span>
            {facts.id && <span className="pf-id id">{facts.id}</span>}
          </>
        )}
        {facts.tags.map((t) => (
          <span key={t} className="pf-tag">
            {t}
          </span>
        ))}
        {pinned && (
          <span className="pf-pinned" aria-label="Pinned position">
            · pinned
          </span>
        )}
      </div>
      <div className="pf-label">{label}</div>
      {meta !== undefined ? meta : node.sublabel && !facts.tags.includes(node.sublabel) ? <div className="pf-meta">{node.sublabel}</div> : null}
      {facts.flags && (
        <div className="pf-flags">
          <span className="dot warn" aria-hidden /> {facts.flags}
        </div>
      )}
      <Handle type="source" position={down ? Position.Bottom : Position.Right} className="pf-handle" />
    </div>
  );
}
