import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";

/**
 * The drafts screen keeps one Workspace (so the notes list stays mounted while notes switch),
 * but the right panel's content belongs to the open editor: its sources, revisions and actions
 * share the editor's save state. The page renders a <SlotTarget> in each right-panel tab and the
 * editor portals its content into it with <PanelSlot>. Portals keep the editor's React tree, so
 * state, queries and callbacks work as if the content were rendered inside the editor.
 */

export type RightTab = "sources" | "history" | "details" | "outline";

interface Ctx {
  targets: Partial<Record<RightTab, HTMLElement>>;
  register: (name: RightTab, el: HTMLElement | null) => void;
  openTab: (name: RightTab) => void;
}

const SlotContext = createContext<Ctx>({ targets: {}, register: () => {}, openTab: () => {} });

export function SlotProvider({ openTab, children }: { openTab: (name: RightTab) => void; children: ReactNode }) {
  const [targets, setTargets] = useState<Partial<Record<RightTab, HTMLElement>>>({});
  const register = useCallback((name: RightTab, el: HTMLElement | null) => {
    setTargets((prev) => {
      if ((prev[name] ?? null) === el) return prev;
      const next = { ...prev };
      if (el) next[name] = el;
      else delete next[name];
      return next;
    });
  }, []);
  const value = useMemo(() => ({ targets, register, openTab }), [targets, register, openTab]);
  return <SlotContext.Provider value={value}>{children}</SlotContext.Provider>;
}

/** Where a right-panel tab's content lands. `empty` shows while nothing is portalled in. */
export function SlotTarget({ name, empty }: { name: RightTab; empty: string }) {
  const { register } = useContext(SlotContext);
  const ref = useCallback((el: HTMLDivElement | null) => register(name, el), [name, register]);
  return <div ref={ref} className="u4-slot" data-empty={empty} />;
}

/** Render children into the named right-panel tab (nothing until that tab has been shown). */
export function PanelSlot({ name, children }: { name: RightTab; children: ReactNode }) {
  const { targets } = useContext(SlotContext);
  const el = targets[name];
  return el ? createPortal(children, el) : null;
}

/** Switch the right panel to a tab and open it if collapsed. */
export function useOpenTab() {
  return useContext(SlotContext).openTab;
}
