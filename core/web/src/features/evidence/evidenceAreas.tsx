import type { EvidenceRow } from "@caseorg/api-client/api";
import { createContext, useContext, type ReactNode } from "react";

/**
 * Another part of a case an evidence item can be filed in as a separate copy (the legal app adds "File as court
 * document"). The evidence item itself never moves or changes kind.
 */
export interface EvidenceArea {
  /** The other part, e.g. "court_documents". */
  key: string;
  /** The menu entry, e.g. "File as court document". */
  label: string;
  /** Start it: usually opens that part's own form with the item chosen. */
  moveTo: (row: EvidenceRow) => void;
  /** Rows this area takes (e.g. not emails). Default: every row. */
  accepts?: (row: EvidenceRow) => boolean;
}

/** A hook the app supplies; called on the evidence screen with the case code. Same function for the app's life. */
export type UseEvidenceAreas = (code: string) => EvidenceArea[];

const none: UseEvidenceAreas = () => [];
const Ctx = createContext<UseEvidenceAreas>(none);

export function EvidenceAreasProvider({ use, children }: { use: UseEvidenceAreas; children: ReactNode }) {
  return <Ctx.Provider value={use}>{children}</Ctx.Provider>;
}

export function useEvidenceAreas(code: string): EvidenceArea[] {
  return useContext(Ctx)(code);
}
