import type { ReactNode } from "react";
import type { Pinpoint, PinpointRole } from "./types";

/** Whose argument it is, as a shape: filled = our side, dashed = the opposing side, ring = anyone else. */
export function SideMark({ side }: { side: string }) {
  return <span className={`dot ${side === "ours" ? "u5-dot-core" : side === "opposing" ? "u5-dot-later" : "m-ring"}`} aria-hidden />;
}

/** How a pinpoint is used, as a mark and a word: "Supporting", "Distinguishing". */
export function RoleChip({ role, children }: { role: PinpointRole; children: ReactNode }) {
  return <span className={`status-chip au-role au-role--${role}`}>{children}</span>;
}

/** "Paragraphs 14–16", "Paragraph 14" or "Page 3". */
export function pinpointHeading(p: Pick<Pinpoint, "kind" | "start" | "end">): string {
  const range = !!p.end && p.end !== p.start;
  const word = p.kind === "page" ? "Page" : "Paragraph";
  return `${word}${range ? "s" : ""} ${pinpointNumbers(p)}`;
}

/** "14–16" or "14": the numbers alone, for the margin. */
export function pinpointNumbers(p: Pick<Pinpoint, "start" | "end">): string {
  return p.end && p.end !== p.start ? `${p.start}–${p.end}` : p.start;
}
