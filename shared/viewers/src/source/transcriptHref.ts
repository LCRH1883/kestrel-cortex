import type { Anchor } from "../pdf/types";

/** The lines a plain-text transcript passage was taken from ("TR-0002 14:3–14:9"), and where they open. Null for any other passage. */
export function transcriptLines(code: string, anchor?: Pick<Anchor, "locator">): { where: string; href: string } | null {
  const at = anchor?.locator;
  if (at?.kind !== "transcript") return null;
  return {
    where: `${at.label} ${at.range}`,
    href: `/c/${encodeURIComponent(code)}/transcripts?t=${at.transcript_id}&at=${encodeURIComponent(at.range)}`,
  };
}
