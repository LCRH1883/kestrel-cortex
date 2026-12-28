import type { LinkRow, MatrixClaim } from "../api";

export function findLink(claim: MatrixClaim, localId: string): LinkRow | undefined {
  return [...claim.propositions, ...claim.elements.flatMap((e) => e.propositions)].find(
    (l) => l.proposition.local_id === localId,
  );
}

/** A reasoning step concluding on an element or allegation (issue matrix `inferences`). Optional until the server
 *  sends it. */
export interface StepRef {
  local_id: string;
  reasoning: string;
  review_status: string;
  flags: ({ code?: string; text?: string } | string)[];
}

export const stepsOf = (row: object): StepRef[] => (row as { inferences?: StepRef[] }).inferences ?? [];
