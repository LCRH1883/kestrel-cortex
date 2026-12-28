import { createContext, useContext, useEffect, useState, type Dispatch, type ReactNode, type SetStateAction } from "react";

/**
 * What the open screen offers the AI view (AI in context): the selection a question can be about, and the jobs
 * that fit this place (their own buttons, which keep their own flows). A screen publishes it with useAiHere; the
 * AI view reads it. Nothing is published outside a case.
 */
export interface AiHere {
  /** Evidence labels the screen has selected (open item or ticked rows), with a short name for them. */
  selection?: { labels: string[]; title: string };
  /** Heading for the jobs, e.g. "For the 3 selected files". */
  jobsTitle?: string;
  /** The jobs that fit here, each with its own words about where it runs. */
  jobs?: ReactNode;
}

const Value = createContext<AiHere | null>(null);
const Setter = createContext<Dispatch<SetStateAction<AiHere | null>> | null>(null);
const Open = createContext<() => void>(() => {});

/** Holds what the open screen offers; `open` shows the AI view on the open screen. */
export function AiHereProvider({ open, children }: { open: () => void; children: ReactNode }) {
  const [here, setHere] = useState<AiHere | null>(null);
  return (
    <Setter.Provider value={setHere}>
      <Open.Provider value={open}>
        <Value.Provider value={here}>{children}</Value.Provider>
      </Open.Provider>
    </Setter.Provider>
  );
}

/** Offer a selection and jobs to the AI view while this screen is open; re-published when `deps` change. */
export function useAiHere(here: AiHere | null, deps: unknown[]) {
  const set = useContext(Setter);
  useEffect(() => {
    if (!set) return;
    set(here);
    // Only clear what this screen published; another screen may already have taken over.
    return () => set((current) => (current === here ? null : current));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [set, ...deps]);
}

export const useAiHereValue = () => useContext(Value);

/** Show the AI view on the open screen (e.g. an "AI…" button beside a selection). */
export const useOpenAi = () => useContext(Open);
