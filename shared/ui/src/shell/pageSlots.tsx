import { createContext, useContext, type ReactNode } from "react";
import { createPortal } from "react-dom";

export interface Slots {
  title: HTMLElement | null;
  actions: HTMLElement | null;
  panels: HTMLElement | null;
  tabs: HTMLElement | null;
}

export const PageSlots = createContext<Slots>({ title: null, actions: null, panels: null, tabs: null });

export function Into({ slot, children }: { slot: keyof Slots; children: ReactNode }) {
  const at = useContext(PageSlots)[slot];
  return at && children ? createPortal(children, at) : null;
}

/** The show/hide buttons of the side panels (Workspace fills this). */
export function PagePanels({ children }: { children: ReactNode }) {
  return <Into slot="panels">{children}</Into>;
}
