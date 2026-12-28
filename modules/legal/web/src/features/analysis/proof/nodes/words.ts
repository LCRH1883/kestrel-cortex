// Words for the proof map: every state on the canvas and in the table is written out, never shown by colour alone.
// Neutral language only: a step, challenge or prompt is never a finding or an outcome.

import type { GroupKind, ProofEdge, ProofFlag, ProofNode, ProofNodeKind, ReviewStatus } from "../types";

export const KIND_WORDS: Record<ProofNodeKind, string> = {
  use: "Evidence use",
  anchor: "Source passage",
  prop: "Proposition",
  inference: "Reasoning step",
  element: "Element",
  claim: "Allegation",
  argument: "Argument",
  challenge: "Challenge",
  pin: "Authority",
  relief: "Relief sought",
  ruling: "Court ruling",
};

const SIDE_WORDS: Record<string, string> = { ours: "Our side", opposing: "Opposing", neutral: "Neutral" };
export const sideWords = (side?: string | null) => (side ? (SIDE_WORDS[side] ?? side) : null);

const CHALLENGE_WORDS: Record<string, string> = {
  contrary_premise: "Contrary premise",
  competing_cause: "Competing cause",
  credibility: "Credibility",
  rebuttal: "Rebuttal",
  undercutting: "Undercutting",
};
export const challengeWords = (k?: string | null) => (k ? (CHALLENGE_WORDS[k] ?? cap(k.replace(/_/g, " "))) : null);

const ROLE_WORDS: Record<string, string> = {
  supporting: "Supporting",
  adverse: "Adverse",
  limiting: "Limiting",
  distinguishing: "Distinguishing",
};
export const roleWords = (r?: string | null) => (r ? (ROLE_WORDS[r] ?? cap(r)) : null);

const REVIEW_WORDS: Record<ReviewStatus, string> = {
  proposed: "Proposed",
  reviewed: "Reviewed",
  rejected: "Rejected",
  draft: "Draft",
  final: "Final",
};
export const reviewWords = (s?: ReviewStatus | string | null) =>
  s ? (REVIEW_WORDS[s as ReviewStatus] ?? cap(String(s))) : null;

export const GROUP_WORDS: Record<GroupKind, string> = {
  joint: "jointly required",
  alternative: "any one of",
  context: "context",
};

/** Only a ruling box says this. Reviewing a link never does. */
export const MADE_BY_COURT = "Made by the court";

/** What a link's review state means for the link itself. */
export const linkReviewWords = (s?: string | null) => (s ? `Link ${s}` : null);

function cap(s: string) {
  return s ? s[0].toUpperCase() + s.slice(1) : s;
}

/** "Review: 2 prompts". */
export function flagsText(flags: ProofFlag[]): string | null {
  if (!flags.length) return null;
  return `Review: ${flags.length} ${flags.length === 1 ? "prompt" : "prompts"}`;
}

/** Premise group words, e.g. "A · jointly required", "B · any one of", "C · context". */
export function groupText(g: NonNullable<ProofEdge["group"]>): string {
  return `${g.label} · ${GROUP_WORDS[g.kind] ?? g.kind_label}`;
}

const CITE_WORDS: Record<string, string> = { supports: "cited in support", challenges: "cited against", qualifies: "cited as a qualification" };

/** The words drawn on an edge (and listed in the table). */
export function edgeText(e: ProofEdge): string {
  switch (e.kind) {
    case "PREMISE":
      return e.group ? groupText(e.group) : "premise";
    case "CONCLUDES":
      return "concludes";
    case "REBUTS":
      return `rebuts${e.role ? ` · ${(challengeWords(e.role) ?? "").toLowerCase()}` : ""}`;
    case "UNDERCUTS":
      return `undercuts${e.role ? ` · ${(challengeWords(e.role) ?? "").toLowerCase()}` : ""}`;
    case "CHALLENGES_PREMISE":
      return `challenges premise${e.role ? ` · ${(challengeWords(e.role) ?? "").toLowerCase()}` : ""}`;
    case "CITES":
      return e.role ? (CITE_WORDS[e.role] ?? `cited · ${e.role}`) : "cited";
    case "RAISES":
      return "raises";
    case "GOVERNED_BY":
      return e.role ? `authority · ${e.role}` : "authority";
    case "SUPPORTS":
      return "supports";
    case "CONTRADICTS":
      return "contradicts";
    case "QUALIFIES":
      return "qualifies";
    case "PART_OF":
      return "element of";
    case "RELATES_TO_ISSUE":
      return "relates to element";
    case "IN_ARGUMENT":
      return "in argument";
    case "RELIEF_CLAIM":
      return "claim for relief";
    case "RELIEF_BASIS":
      return e.role === "legal" ? "legal basis for" : "factual basis for";
    case "RULING_ON":
      return "court ruling linked to";
    default:
      return e.label || String(e.kind).toLowerCase();
  }
}

/** Line style per edge, so the meaning survives without colour: joint premises solid, alternatives dashed, context
 * dash-dot; conclusions solid and bold; challenges long-dashed; sources dotted. */
export function edgeLine(e: ProofEdge): { dash?: string; width: number; className: string } {
  switch (e.kind) {
    case "PREMISE": {
      const k = e.group?.kind ?? "joint";
      if (k === "alternative") return { dash: "7 4", width: 2, className: "pf-e-alt" };
      if (k === "context") return { dash: "6 3 1.5 3", width: 1.5, className: "pf-e-context" };
      return { width: 2, className: "pf-e-joint" };
    }
    case "CONCLUDES":
      return { width: 3.5, className: "pf-e-concl" };
    case "REBUTS":
    case "UNDERCUTS":
    case "CHALLENGES_PREMISE":
      return { dash: "10 5", width: 2, className: "pf-e-chal" };
    case "CITES":
    case "SUPPORTS":
    case "CONTRADICTS":
    case "QUALIFIES":
      return { dash: "2 4", width: 1.75, className: "pf-e-cite" };
    case "RULING_ON":
      return { width: 2.5, className: "pf-e-plain" };
    default:
      return { width: 1.25, className: "pf-e-plain" };
  }
}

/** Per-node facts in words, shared by the node boxes and the table. */
export interface NodeFacts {
  kind: string;
  id?: string | null;
  /** "Our side", "Opposing", "Contrary premise", "Supporting", "p. 5" … */
  tags: string[];
  proponent?: string | null;
  review?: string | null;
  flags?: string | null;
}

export function nodeFacts(n: ProofNode, edges: ProofEdge[]): NodeFacts {
  const d = (n.detail ?? {}) as Record<string, unknown>;
  const str = (k: string) => (typeof d[k] === "string" && d[k] ? (d[k] as string) : null);
  const tags: string[] = [];
  if (n.kind === "argument" || n.kind === "challenge") {
    const s = sideWords(n.side);
    if (s && (n.kind === "argument" || n.side !== "neutral")) tags.push(s);
  }
  if (n.kind === "challenge") {
    const own = str("kind_label") ?? challengeWords(str("kind"));
    const viaEdge = edges.find(
      (e) => e.source === n.id && (e.kind === "REBUTS" || e.kind === "UNDERCUTS" || e.kind === "CHALLENGES_PREMISE") && e.role,
    )?.role;
    const k = own ?? challengeWords(viaEdge);
    if (k) tags.unshift(k);
  }
  if (n.kind === "pin") {
    const role = str("role") ?? edges.find((e) => e.source === n.id && e.kind === "GOVERNED_BY" && e.role)?.role ?? null;
    const w = roleWords(role);
    if (w) tags.push(w);
  }
  if (n.kind === "ruling") tags.push(MADE_BY_COURT);
  if ((n.kind === "use" || n.kind === "anchor") && n.source?.page) tags.push(`p. ${n.source.page}`);
  return {
    kind: (n.kind === "ruling" && str("kind_label")) || (KIND_WORDS[n.kind] ?? n.kind),
    id: n.record.local_id ?? null,
    tags,
    proponent: n.proponent ?? null,
    review: reviewWords(n.review_status),
    flags: flagsText(n.flags),
  };
}

/** One-line description for the table, the toolbar and aria labels. */
export function nodeLine(n: ProofNode | undefined, fallback: string): string {
  if (!n) return fallback;
  const id = n.record.local_id ? `${n.record.local_id} ` : "";
  return `${KIND_WORDS[n.kind] ?? n.kind} ${id}· ${n.label}`;
}
