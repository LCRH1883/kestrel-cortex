import { createContext, useContext, type ReactNode } from "react";

/** A row another module lists on the case Correspondence screen (the legal app: letters written in the app). */
export interface CorrespondenceExtraRow {
  /** Its address on the screen: /c/<code>/correspondence/<key>. Never looks like an item label (e.g. "letter-12"). */
  key: string;
  title: string;
  /** One line under the title, e.g. "Letter · Draft · Alice → Defendants". */
  secondary: string;
  /** "2026-04-15", or null when undated. */
  date: string | null;
}

export interface CorrespondenceExtension {
  /** The section's heading, e.g. "Letters written here". */
  title: string;
  rows: CorrespondenceExtraRow[];
  /** Buttons above the list, e.g. New letter and Templates. */
  actions?: ReactNode;
  /** The centre panel for one of its keys, or null when the key is not its own. */
  detail: (key: string) => ReactNode | null;
  /** Drawers and dialogs it needs mounted. */
  nodes?: ReactNode;
}

/** A hook the app supplies, called on the case Correspondence screen. Same function for the app's life. */
export type UseCorrespondenceExtension = (code: string, open: (key?: string) => void) => CorrespondenceExtension | null;

const none: UseCorrespondenceExtension = () => null;
const Ctx = createContext<UseCorrespondenceExtension>(none);

export function CorrespondenceExtensionProvider({ use, children }: { use: UseCorrespondenceExtension; children: ReactNode }) {
  return <Ctx.Provider value={use}>{children}</Ctx.Provider>;
}

export function useCorrespondenceExtension(code: string, open: (key?: string) => void): CorrespondenceExtension | null {
  return useContext(Ctx)(code, open);
}
