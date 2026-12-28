import type { ProofNode, ProofNodeKind } from "../types";

/** The form to open for a relief or ruling link; either end may already be chosen. */
export type CourtMode =
  | { kind: "relief-link"; relief?: string; target?: string }
  | { kind: "ruling-link"; term?: number; target?: string };

const RELIEF_RESTS_ON: ProofNodeKind[] = ["claim", "element", "prop"];
export const RULING_CAN_ADDRESS: ProofNodeKind[] = ["claim", "element", "prop", "inference", "relief"];

/** What a line drawn to or from a relief or ruling box means, in either direction; null when neither end is one. */
export function courtConnection(s: ProofNode, t: ProofNode): CourtMode | { kind: "refuse"; why: string } | null {
  const ruling = s.kind === "ruling" ? s : t.kind === "ruling" ? t : null;
  if (ruling) {
    const other = ruling === s ? t : s;
    if (RULING_CAN_ADDRESS.includes(other.kind))
      return { kind: "ruling-link", term: ruling.record.id, target: `${other.kind}:${other.record.id}` };
    return {
      kind: "refuse",
      why: "A court ruling can be linked to an allegation, element, proposition, reasoning step or relief. It is never evidence for, or part of, another ruling here.",
    };
  }
  const relief = s.kind === "relief" ? s : t.kind === "relief" ? t : null;
  if (!relief) return null;
  const other = relief === s ? t : s;
  if (RELIEF_RESTS_ON.includes(other.kind))
    return { kind: "relief-link", relief: relief.record.local_id ?? undefined, target: `${other.kind}:${other.record.id}` };
  return { kind: "refuse", why: "Relief rests on an allegation, a legal element or a factual proposition. Link it to one of those." };
}
