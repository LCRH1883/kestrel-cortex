import type { ReactNode } from "react";

/** What the mark in front of a line says. Always a shape and a word, never colour alone. */
export type CheckState = "look" | "check" | "ready";

export const CHECK_WORDS: Record<CheckState, string> = { look: "Look at this", check: "To check", ready: "Ready" };

/** At most one: a place to go, or a button. A button with `open` shows or hides the line's `details`. */
export type CheckLink = { label: string; to: string; newTab?: boolean } | { label: string; onClick: () => void; open?: boolean };

export interface CheckItem {
  key: string;
  state: CheckState;
  /** One short sentence. */
  title: ReactNode;
  /** A quiet second line. */
  text?: ReactNode;
  link?: CheckLink;
  /** Shown under the line, unless its button says `open: false`. */
  details?: ReactNode;
}

/** A line's details are hidden only while its own button says they are closed. */
export function showsDetails(item: CheckItem): boolean {
  if (!item.details) return false;
  return !(item.link && "onClick" in item.link && item.link.open === false);
}

/** How many lines ask a person to do something. */
export const openCount = (items: CheckItem[]) => items.filter((item) => item.state !== "ready").length;
