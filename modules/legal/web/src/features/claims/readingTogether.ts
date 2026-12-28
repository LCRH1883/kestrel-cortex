/** While the AI on this computer reads related passages in the background, the screen looks again now and then. */
export const LOOK_AGAIN_MS = 10_000;
export const MOST_LOOKS = 18; // three minutes

export const NOT_READ = "The AI on this computer did not help with this fact. It does not read very long facts, or facts that come from a file kept from AI.";

export type Reading = "none" | "reading" | "ready" | "later";

interface Looked {
  reading_together?: boolean;
}

/** Where the reading stands, from the first answer and the newest look. */
export function readingState(first: Looked | undefined, newest: Looked | undefined, looks: number): Reading {
  if (!first?.reading_together) return "none";
  if (newest && !newest.reading_together) return "ready";
  return looks >= MOST_LOOKS ? "later" : "reading";
}

/** The newest list replaces the first one only when it is complete and no copy has been chosen in the first. */
export function shownResult<T extends Looked>(first: T | undefined, newest: T | undefined, copiesChosen: boolean): T | undefined {
  return readingState(first, newest, 0) === "ready" && !copiesChosen ? newest : first;
}

export function readingNote(state: Reading, copiesChosen: boolean): string {
  if (state === "reading") return "The AI on this computer is reading related passages together. The list updates when it is done.";
  if (state === "later") return "The AI is still reading related passages. Run Find evidence again later.";
  if (state === "ready" && copiesChosen) return "The AI has finished reading related passages. Run Find evidence again to see the new list.";
  return "";
}
