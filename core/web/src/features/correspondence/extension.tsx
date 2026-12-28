import { createContext, useContext, type ReactNode } from "react";
import type { ContextMenuItem } from "@caseorg/ui/menus/ContextMenu";
import type { SidePanel } from "@caseorg/ui/shell/Workspace";
import type { CorrWay } from "./corrRows";
import type { MessageDetail } from "./types";

/** A row another module lists on the case Correspondence screen (the legal app: letters written in the app). */
export interface CorrespondenceExtraRow {
  /** Its address on the screen: /c/<code>/correspondence/<key>. Never looks like an item label (e.g. "letter-12"). */
  key: string;
  title: string;
  channel?: string;
  way: CorrWay;
  /** Its stage in words, e.g. "Ready for signature"; shown in place of the direction's own word. */
  stage?: string;
  /** "From" or "To" people, e.g. "To Northgate Property Holdings". */
  who: string;
  /** One line under the title, e.g. "Letter written here". */
  secondary: string;
  /** "2026-04-15", or null when undated. */
  date: string | null;
  /** Chips at the end of the row, e.g. "1 overdue". */
  marks?: ReactNode;
}

export interface CorrespondenceExtension {
  rows: CorrespondenceExtraRow[];
  pending?: boolean;
  error?: string;
  /** Buttons in the list's header, the blue one last, e.g. Templates and New letter. */
  actions?: ReactNode;
  /** The screen for one of its keys, drawn beside the list `left`; null when the key is not its own. */
  detail: (key: string, left: SidePanel) => ReactNode | null;
  /** Chips at the end of a message's row, by the message's label. */
  messageMarks?: Record<string, ReactNode>;
  /** One more "+ Filter" field, and the messages (labels) and rows (keys) each of its values leaves in the list. */
  markFilter?: {
    label: string;
    options: { value: string; label: string }[];
    find: (value: string) => { messages: string[]; rows: string[] };
  };
  /** A band between an open message's header and its text. */
  messageBand?: (message: MessageDetail) => ReactNode;
  /** More actions in an open message's ⋯ menu. */
  messageActions?: (message: MessageDetail) => ContextMenuItem[];
  /** Drawers and dialogs it needs mounted. */
  nodes?: ReactNode;
}

/** A hook the app supplies, called on the case Correspondence screen. Same function for the app's life. */
export type UseCorrespondenceExtension = (code: string, open: (key?: string) => void, query: string) => CorrespondenceExtension | null;

const none: UseCorrespondenceExtension = () => null;
const Ctx = createContext<UseCorrespondenceExtension>(none);

export function CorrespondenceExtensionProvider({ use, children }: { use: UseCorrespondenceExtension; children: ReactNode }) {
  return <Ctx.Provider value={use}>{children}</Ctx.Provider>;
}

export function useCorrespondenceExtension(code: string, open: (key?: string) => void, query: string): CorrespondenceExtension | null {
  return useContext(Ctx)(code, open, query);
}
