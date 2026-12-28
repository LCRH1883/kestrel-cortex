import { createContext, useContext, type ComponentType, type ReactNode } from "react";

/**
 * A section a product adds to the evidence inspector's Details tab, below the item's own details (the legal app adds
 * the item's production status and "Confirm redacted version"). Same component for the app's life.
 */
export type EvidenceDetailExtra = ComponentType<{ code: string; label: string }>;

const Ctx = createContext<EvidenceDetailExtra | null>(null);

const ReviewCtx = createContext<EvidenceDetailExtra | null>(null);

export function useEvidenceReviewExtra() {
  return useContext(ReviewCtx);
}

export function EvidenceExtrasProvider({ details, review, children }: {
  details: EvidenceDetailExtra; review?: EvidenceDetailExtra; children: ReactNode;
}) {
  return <Ctx.Provider value={details}><ReviewCtx.Provider value={review ?? null}>{children}</ReviewCtx.Provider></Ctx.Provider>;
}

export function useEvidenceDetailExtra(): EvidenceDetailExtra | null {
  return useContext(Ctx);
}
