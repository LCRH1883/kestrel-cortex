import { createContext, useContext, useEffect, useRef, type MutableRefObject } from "react";

/**
 * A screen that takes dropped files. While a screen registers one, a file dropped anywhere on the window goes to
 * it instead of the evidence import; the most recently registered target wins.
 */
export interface FileDropTarget {
  /** Shown on the drop overlay, e.g. "Add a court document". */
  title: string;
  /** Second line of the overlay. */
  detail?: string;
  onFiles: (files: File[]) => void;
}

export type DropTargetRef = MutableRefObject<FileDropTarget | null>;

export interface DropTargetRegistry {
  push: (target: DropTargetRef) => () => void;
}

export const DropTargetContext = createContext<DropTargetRegistry | null>(null);

/** Registers `target` while the calling screen is mounted; pass null to stop taking drops. */
export function useFileDropTarget(target: FileDropTarget | null) {
  const registry = useContext(DropTargetContext);
  const ref = useRef<FileDropTarget | null>(target);
  ref.current = target;
  const active = target !== null;
  useEffect(() => {
    if (!registry || !active) return;
    return registry.push(ref);
  }, [registry, active]);
}

/** The target that takes a drop now: the newest registered one that is still active. */
export function currentTarget(stack: DropTargetRef[]): FileDropTarget | null {
  for (let i = stack.length - 1; i >= 0; i -= 1) {
    const t = stack[i].current;
    if (t) return t;
  }
  return null;
}
