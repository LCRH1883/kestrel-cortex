import { Button } from "antd";
import { createContext, useContext, useState, type ComponentType, type ReactNode } from "react";
import type { Anchor } from "../pdf/types";
import { useReadOnly } from "./readOnly";

export interface PassageToolRequest {
  code: string;
  tool: string;
  resolve: () => Promise<Anchor>;
  defaultClaim?: string;
}

export interface PassageTools {
  items: { key: string; label: string; icon: ReactNode }[];
  Dialog: ComponentType<{ request: PassageToolRequest; onClose: () => void }>;
}

export const PassageToolsContext = createContext<PassageTools | null>(null);
export const usePassageTools = () => useContext(PassageToolsContext);

/** Leave the dialog mounted when a button takes focus and the DOM selection collapses. */
export function usePassageToolBar() {
  const tools = usePassageTools();
  const readOnly = useReadOnly();
  const [request, open] = useState<PassageToolRequest | null>(null);
  return {
    /** The same tools as menu entries, for a bar with little room. */
    entries: (selection: Omit<PassageToolRequest, "tool">) => readOnly ? [] : (tools?.items ?? []).map(({ key, label, icon }) => (
      { key, label, icon, onSelect: () => open({ ...selection, tool: key }) }
    )),
    buttons: (selection: Omit<PassageToolRequest, "tool">) => readOnly ? null : tools?.items.map(({ key, label, icon }) => (
      <Button key={key} size="small" icon={icon} data-passage-tool={key} onClick={() => open({ ...selection, tool: key })}>
        {label}
      </Button>
    )),
    dialog: !readOnly && request && tools ? <tools.Dialog request={request} onClose={() => open(null)} /> : null,
  };
}
