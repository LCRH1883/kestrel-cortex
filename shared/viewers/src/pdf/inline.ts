import { createContext, useContext } from "react";

/**
 * When true, the reader's passage tools (Link to claim, Passages on this page) open
 * docked inside the reader's own panel instead of in a modal or drawer. The claims
 * workbench sets it for the source in its right panel; the full-page reader keeps
 * the default (modal and drawer) unless it opts in with <InlineForms.Provider value>.
 */
export const InlineForms = createContext(false);
export const useInlineForms = () => useContext(InlineForms);
