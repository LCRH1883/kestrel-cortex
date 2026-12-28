import { useQuery } from "@tanstack/react-query";
import type { CourtMode } from "../court/connect";
import type { ChallengePrefill } from "../forms/ChallengeForm";
import type { InferencePrefill } from "../forms/InferenceForm";
import { inferenceKey, proofApi, shorten, type PickerData } from "../mutations";
import type { ProofInspectorProps, ProofNode, ProofNodeKind, ProofResponse } from "../types";

/** What the parts of the proof map's details share: the words for a record, the form that is open, and the context. */

export const KIND_WORD: Record<ProofNodeKind, string> = {
  use: "Evidence use",
  anchor: "Source passage",
  prop: "Factual proposition",
  inference: "Reasoning step",
  element: "Legal element",
  claim: "Allegation",
  argument: "Argument",
  challenge: "Challenge",
  pin: "Authority pinpoint",
  relief: "Relief sought",
  ruling: "Court ruling",
};

export const SIDE_WORD: Record<string, string> = { ours: "Ours", opposing: "Opposing", neutral: "Neutral" };

/** Short name for sentences: the local id when there is one ("P2", "I1"), else the label. */
export function nameOf(n: ProofNode | undefined, fallback: string): string {
  if (!n) return fallback;
  if (n.record.local_id && (n.kind === "prop" || n.kind === "inference" || n.kind === "claim" || n.kind === "relief")) return n.record.local_id;
  return `“${shorten(n.label, 60)}”`;
}

/** Node-style reference for forms: "prop:12", "use:30", "inference:4", "element:3", "claim:1", "argument:2". */
export const refOf = (n: ProofNode) => `${n.kind}:${n.record.id}`;

export type Mode =
  | CourtMode
  | { kind: "view" }
  | { kind: "connect"; source: string; target: string }
  | { kind: "new-step"; prefill?: InferencePrefill; intro?: string }
  | { kind: "edit-step"; step: string }
  | { kind: "add-group"; step: string }
  | { kind: "add-premise"; step: string; groupId?: number; fixed?: string; intro?: string }
  | { kind: "premise-note"; step: string; premise: { id: number; note: string } }
  | { kind: "use-as-premise"; premise: string }
  | { kind: "challenge"; step: string; prefill?: ChallengePrefill; intro?: string }
  | { kind: "cite"; owner: { inference: string } | { challenge: number } }
  | { kind: "authority"; step: string };

export type SetMode = (m: Mode) => void;

export interface Ctx {
  code: string;
  proof: ProofResponse | undefined;
  nodes: Map<string, ProofNode>;
  data: PickerData;
  setMode: SetMode;
  onSelect: (id: string | null) => void;
  onScope: ProofInspectorProps["onScope"];
  onOpenSource: ProofInspectorProps["onOpenSource"];
  afterWrite: (gone?: readonly unknown[]) => void;
  /** The allegation in scope, if any (its elements carry the revision an Accept needs). */
  claim?: string;
}

export function useStep(code: string, localId: string | null | undefined) {
  return useQuery({
    queryKey: inferenceKey(code, localId ?? ""),
    queryFn: () => proofApi.inference(code, localId!),
    enabled: !!localId,
    retry: false,
  });
}
