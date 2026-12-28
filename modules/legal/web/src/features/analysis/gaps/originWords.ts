import type { OriginCandidate, OriginCheckStatus, OriginComparison } from "../insights/types";

/** What a possible common origin does to the source counts right now, in words. */
export function stateText(c: Pick<OriginCandidate, "group" | "group_status" | "counted_once">): string {
  if (c.group && c.group_status === "independent") return `Reviewed in ${c.group} as separate sources`;
  if (c.group && c.group_status === "reviewed") return `Reviewed in ${c.group} as one source`;
  if (c.counted_once) return "Already counted once: the files are identical";
  if (c.group) return `Suggested, in ${c.group}: counted separately until you decide`;
  return "Suggested: counted separately until you decide";
}

export function checkText(s: OriginCheckStatus): string {
  const failed = s.failed ? ` ${s.failed} could not be compared.` : "";
  if (s.checked < s.total) return `Compared ${s.checked} of ${s.total} readable items. The rest are checked in the background.${failed}`;
  return `All ${s.total} readable items compared. Chats, spreadsheets and unread files are not included.${failed}`;
}

/** Accepting works on whole items, so say when the first one also says something of its own. */
export function ownWordsNote(c: Pick<OriginComparison, "own_words" | "items">): string | null {
  if (c.own_words < 3) return null;
  return `${c.items[0].label} also has about ${c.own_words} words of its own. “Same source” counts the whole item with ${c.items[1].label}, including those words.`;
}
