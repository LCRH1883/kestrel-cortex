import type { NodeTypes } from "@xyflow/react";
import type { ProofNodeKind } from "../types";
import { ReliefNode, RulingNode } from "./court";
import { ArgumentNode, ChallengeNode, ClaimNode, ElementNode, InferenceNode, PinNode, PropNode, SourceNode } from "./kinds";

/** React Flow node type per ProofNodeKind (the node's `type` is its kind). Defined once, outside render. */
export const PROOF_NODE_TYPES: Record<ProofNodeKind, NodeTypes[string]> = {
  use: SourceNode,
  anchor: SourceNode,
  prop: PropNode,
  inference: InferenceNode,
  element: ElementNode,
  claim: ClaimNode,
  argument: ArgumentNode,
  challenge: ChallengeNode,
  pin: PinNode,
  relief: ReliefNode,
  ruling: RulingNode,
};

export type { ProofFlowNode, ProofNodeData } from "./ProofNodeBox";
export * from "./words";
