import type { ReviewCitation } from "./ocrCitationTypes";

const USAGE_LABELS: Record<string, [string, string]> = {
  comments: ["comment", "comments"],
  tags: ["tag", "tags"],
  passage_flags: ["importance mark", "importance marks"],
  proposition_positions: ["party position", "party positions"],
  evidence_uses: ["evidence link", "evidence links"],
  reasoning_sources: ["reasoning source", "reasoning sources"],
  authority_pinpoints: ["pinpoint", "pinpoints"],
  event_accounts: ["timeline account", "timeline accounts"],
  relation_sources: ["timeline relation", "timeline relations"],
  frozen_binders: ["frozen binder", "frozen binders"],
  pinned_evidence_uses: ["accepted proposal link", "accepted proposal links"],
  draft_links: ["saved note", "saved notes"],
  shared_event_accounts: ["shared timeline account", "shared timeline accounts"],
  shared_relation_sources: ["shared timeline relation", "shared timeline relations"],
};

export function formatUsageCounts(counts: Record<string, number>): string {
  const parts: string[] = [];
  for (const [key, value] of Object.entries(counts)) {
    if (!Number.isFinite(value) || value <= 0) continue;
    const forms = USAGE_LABELS[key];
    const label = forms ? (value === 1 ? forms[0] : forms[1]) : key.replace(/_/g, " ");
    parts.push(`${value} ${label}`);
  }
  return parts.join(", ");
}

/** Map a UTF-16 offset in a browser textarea (CRLF normalized to LF) back to the stored text. */
export function mapTextareaOffset(storedText: string, textareaValue: string, index: number): number {
  const breaks = [...storedText.matchAll(/\r\n|\r|\n/g)];
  const lineIndex = textareaValue.slice(0, index).split("\n").length - 1;
  const crlfBefore = breaks.slice(0, lineIndex).filter((match) => match[0] === "\r\n").length;
  return index + crlfBefore;
}

export function movedPageNotice(
  oldStart: number | null,
  oldEnd: number | null,
  suggestedPages: number[],
): string | null {
  if (oldStart == null || suggestedPages.length === 0) return null;
  const unique = Array.from(new Set(suggestedPages));
  const oldRange = oldEnd != null && oldEnd !== oldStart ? `pages ${oldStart}–${oldEnd}` : `page ${oldStart}`;
  const newRange = unique.length > 1 ? `pages ${unique.join(", ")}` : `page ${unique[0]}`;
  if (unique.length === 1 && unique[0] === oldStart && (oldEnd == null || oldEnd === oldStart)) return null;
  return `Matching passage moved from ${oldRange} to ${newRange}.`;
}

/** Why a person is asked about this passage, in one plain sentence. */
export function reviewReason(item: Pick<ReviewCitation, "kind" | "status" | "candidates" | "same_area" | "usage_counts">): string {
  if (item.kind === "region") {
    return item.same_area
      ? "This is a marked area of a page. Compare the page to see whether the area still fits."
      : "This is a marked area of a page that the current reading does not have.";
  }
  if (item.kind !== "text") return "This passage has no words to look for. Check it by hand.";
  switch (item.status) {
    case "exact_match":
      return Object.keys(item.usage_counts).length
        ? "The same words are there. The app follows this passage by itself in a moment, or you can choose now."
        : "The same words are there.";
    case "several_matches":
      return item.candidates.length > 1
        ? "The same words are in more than one place. Choose which one is the passage."
        : "The same words were in more than one place before, so this one may be another passage.";
    case "found_elsewhere":
      return "The words are no longer on this page. The same words are on another page, which may be another passage.";
    default:
      return item.candidates.length
        ? "The words changed. This is the most similar text; check it against the page."
        : "The words were not found in the current text.";
  }
}

/** What the reader says above a passage that still waits for a person. */
export function waitingWords(review: { why: "new_reading" | "new_version"; version: number }): string {
  return review.why === "new_version"
    ? `The file was replaced by version ${review.version}. You see the passage as it was cited, on the earlier version.`
    : "The document's text was read again. You see the passage as it was cited, in the earlier text.";
}
