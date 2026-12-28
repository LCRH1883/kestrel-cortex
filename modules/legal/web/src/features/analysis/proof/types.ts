// Proof and argument map — shapes shared by the canvas and the inspector/forms. Mirrors
// server/analysis/services/proof.py (GET analysis/proof) and services/inferences.py (inference payload).
// Change only together with the server.

export type ProofNodeKind =
  | "use" // a case-specific evidence use (source passage + interpretation)
  | "anchor" // a bare passage cited by a reasoning step or challenge
  | "prop" // factual proposition
  | "inference" // reasoning step
  | "element" // legal element / issue
  | "claim" // allegation / cause of action
  | "argument" // an argument (ours or opposing)
  | "challenge" // a challenge to a step, premise or conclusion
  | "pin" // authority pinpoint use
  | "relief" // relief sought (an existing relief record)
  | "ruling"; // a finding or ruling the court made, with its document, pinpoint and scope

export type ProofEdgeKind =
  | "SUPPORTS" | "CONTRADICTS" | "QUALIFIES" // evidence use → proposition / claim
  | "PREMISE" // premise (prop | use | inference) → inference, within a premise group
  | "CONCLUDES" // inference → its conclusion (prop | element | claim)
  | "PART_OF" // element → claim
  | "RELATES_TO_ISSUE" // proposition → element (ElementProposition)
  | "IN_ARGUMENT" // inference → argument it belongs to
  | "CITES" // use | anchor → inference or challenge (ReasoningSource), with direction
  | "RAISES" // challenger (argument | prop | use | inference) → challenge
  | "REBUTS" // challenge → conclusion node of the target step
  | "UNDERCUTS" // challenge → the target inference itself (also competing_cause)
  | "CHALLENGES_PREMISE" // challenge → the disputed premise's node (contrary_premise, credibility)
  | "GOVERNED_BY" // pin → element | inference | claim | argument
  | "RELIEF_CLAIM" // claim → relief that rests on it
  | "RELIEF_BASIS" // element | prop → relief (role: legal | factual)
  | "RULING_ON"; // ruling → what somebody linked it to (review_status is the link's, never the ruling's)

export type ReviewStatus = "proposed" | "reviewed" | "rejected" | "draft" | "final";
export type GroupKind = "joint" | "alternative" | "context";

/** Read-time review prompts. Never a decision: the text says what to look at, not that anything fails. */
export interface ProofFlag {
  code:
    | "required_premise_challenged" // a premise in a jointly required group is challenged
    | "all_alternatives_challenged" // every premise of an alternatives group is challenged
    | "relies_on_flagged_step" // a premise is another step that itself has flags (dependent reasoning)
    | "undercut" // the step itself is challenged
    | "conclusion_rebutted" // its conclusion is challenged
    | "in_cycle"; // the step is part of a dependency loop
  text: string;
  /** Node/edge ids the prompt is about, for highlighting. */
  refs: string[];
}

export interface ProofNode {
  id: string; // "<kind>:<db id>", e.g. "inference:4", "prop:12", "use:30"
  kind: ProofNodeKind;
  label: string; // ≤ 160 chars
  sublabel?: string | null; // e.g. "I1 · Lee", "EV-0042 p. 5", "Element of A12"
  side?: "ours" | "opposing" | "neutral" | null; // arguments and challenges
  proponent?: string | null;
  review_status?: ReviewStatus | null;
  dispute_state?: string | null;
  flags: ProofFlag[];
  href?: string | null; // canonical record elsewhere in the app
  /** Reader deep link pieces for source-like nodes (use, anchor), to open the Source tab. */
  source?: { label: string; version: number; page: number | null; anchor: number | null } | null;
  record: { type: string; id: number; local_id?: string | null };
  detail?: Record<string, unknown>;
}

export interface ProofEdge {
  id: string; // e.g. "premise:12", "concl:4", "support:30", "chal:7", "by:7", "cite:3", "gov:9", "partof:5"
  source: string;
  target: string;
  kind: ProofEdgeKind;
  label: string;
  /** For PREMISE edges: the premise group. */
  group?: { id: number; label: string; kind: GroupKind; kind_label: string } | null;
  /** CITES direction, pinpoint role (supporting/adverse/limiting/distinguishing), challenge kind. */
  role?: string | null;
  review_status?: ReviewStatus | null;
  record: { type: string; id: number };
}

export interface ProofScope {
  kind: "argument" | "claim" | "element" | "inference";
  id: number;
  local_id?: string | null;
  label: string;
  claim?: { local_id: string; title: string } | null;
}

export interface ProofResponse {
  scope: ProofScope;
  nodes: ProofNode[];
  edges: ProofEdge[];
  /** Premise groups, for drawing a frame or legend per group. */
  groups: { id: number; inference: string; label: string; kind: GroupKind; kind_label: string; premises: string[] }[];
  /** Each cycle as the node ids on it (the layout falls back and the page says so; nothing is removed). */
  cycles: string[][];
  positions: Record<string, { x: number; y: number; pinned: boolean }>;
  truncated: boolean;
  limits: { nodes: number; edges: number; depth: number };
}

/** Inference payload returned by the write endpoints (GET/POST/PATCH inferences). */
export interface InferencePayload {
  id: number;
  local_id: string;
  revision: number;
  argument: { id: number; title: string; side: string } | null;
  conclusion: { kind: "prop" | "element" | "claim"; id: number; local_id?: string | null; label: string };
  reasoning: string;
  proponent: { id: number; name: string; role: string } | null;
  review_status: "proposed" | "reviewed" | "rejected";
  groups: {
    id: number;
    label: string;
    kind: GroupKind;
    kind_label: string;
    order: number;
    premises: { id: number; kind: "prop" | "use" | "inference"; ref_id: number; label: string; note: string; order: number }[];
  }[];
  sources: { id: number; direction: string; explanation: string; evidence_use_id: number | null; anchor_id: number | null; label: string; page_start: number | null }[];
  pinpoints: { id: number; role: string; label: string }[];
  challenges: { id: number; kind: string; kind_label: string; target_premise: number | null; reasoning: string; review_status: string }[];
  flags: ProofFlag[];
}

/** Props of the right-panel inspector (rendered by ProofPage). */
export interface ProofInspectorProps {
  code: string;
  proof: ProofResponse | undefined;
  /** Selected node or edge id, or null. */
  selected: string | null;
  onSelect: (id: string | null) => void;
  /** A connection the user drew on the canvas (source → target node ids), to turn into a domain change via a form. */
  connectRequest: { source: string; target: string } | null;
  onConnectHandled: () => void;
  /** Counts the clicks on the header's "Add reasoning step". */
  newStep?: number;
  /** Shows only one element, argument or step and what it touches. */
  onScope: (kind: "element" | "argument" | "inference", id: string) => void;
  action?: { kind: "premise" | "rebuttal"; target: string };
  /** Opens a passage in the Source tab (writes ?source=&v=&page=&anchor=). */
  onOpenSource: (s: { label: string; version: number; page: number | null; anchor: number | null }) => void;
  /** Called after any successful write so the page re-fetches the projection. */
  onChanged: () => void;
}
