import type { SelectionAction } from "@caseorg/viewers/pdf/PdfReader";
import { createContext, useContext, type ReactNode } from "react";

/** Which document the reader has open. */
export interface ReaderSource {
  code: string;
  label: string;
  version: number | undefined;
}

/**
 * A hook the app supplies to add its own action for text selected in the reader (the legal module
 * adds "Add as pleading paragraph" when the file is a pleading's). Core knows nothing about it.
 * The provided hook must be the same function for the life of the app (it is called as a hook).
 */
export type UseReaderSelectionAction = (source: ReaderSource) => SelectionAction | undefined;

const none: UseReaderSelectionAction = () => undefined;
const Ctx = createContext<UseReaderSelectionAction>(none);

export function ReaderSelectionActionProvider({ use, children }: { use: UseReaderSelectionAction; children: ReactNode }) {
  return <Ctx.Provider value={use}>{children}</Ctx.Provider>;
}

export function useReaderSelectionAction(source: ReaderSource): SelectionAction | undefined {
  return useContext(Ctx)(source);
}
