// "Which paragraph is this?": the unsure number being looked at, and the numbers a person typed. Nothing is saved.
import { useState } from "react";
import type { Typed } from "./decisionKeys";
import type { DecisionCopy, DecisionPiece } from "./types";

export interface NumberInQuestion {
  /** The authority and the reading the paragraph is from: a typed number is good for that text only. */
  scope: string;
  piece: DecisionPiece;
  copy: DecisionCopy;
  runId: number;
}

const NONE: Typed = {};

export function useNumberChecks() {
  const [typed, setTyped] = useState<Record<string, Typed>>({});
  const [at, setAt] = useState<NumberInQuestion | null>(null);
  return {
    at,
    ask: setAt,
    typedIn: (scope: string) => typed[scope] ?? NONE,
    /** An empty number takes a typed one away. */
    type: ({ scope, piece }: NumberInQuestion, number: string) =>
      setTyped((all) => {
        const mine = { ...all[scope] };
        if (number) mine[piece.key] = number;
        else delete mine[piece.key];
        return { ...all, [scope]: mine };
      }),
  };
}

export type NumberChecks = ReturnType<typeof useNumberChecks>;
