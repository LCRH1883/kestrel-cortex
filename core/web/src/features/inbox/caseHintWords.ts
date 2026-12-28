/**
 * Inbox → File in a case: plain words and choices for the suggested cases (``inbox/case-hints``). The suggestions come
 * from the thread, the court file number, the parties and past correspondents; no AI reads the item.
 */

export interface CaseHint {
  proceeding: string;
  /** How many of the chosen items fit this case. */
  matched: number;
  reasons: string[];
}

export interface CaseHints {
  items: number;
  suggestions: CaseHint[];
}

export const MAX_CASES = 20;

/** "Fits 2 of 3 selected items", or nothing for one item or when every item fits. */
export function fitWords(matched: number, items: number): string {
  return items > 1 && matched < items ? `Fits ${matched} of ${items} selected items` : "";
}

/** The suggested cases first, best fit first, then the others in their own order. */
export function suggestedFirst<T extends { code: string }>(cases: T[], hints: CaseHint[]): (T & { hint?: CaseHint })[] {
  const suggested = hints.flatMap((hint) => {
    const found = cases.find((c) => c.code === hint.proceeding);
    return found ? [{ ...found, hint }] : [];
  });
  return [...suggested, ...cases.filter((c) => !suggested.some((s) => s.code === c.code))];
}

/** One message's own answer (``inbox/case-hints?each=1``). */
export interface MessageHint {
  /** One case fits better than any other. */
  clear: boolean;
  suggestions: { proceeding: string; reasons: { kind: string; short: string; text: string }[] }[];
}
export interface PageHints {
  items: number;
  each: Record<string, MessageHint>;
}

export interface SuggestedCases {
  /** One case: it can be filed there with one button. More: they fit equally, and a person chooses. */
  codes: string[];
  /** The line under the case: "Same thread", or "Fits both equally". */
  short: string;
  /** Every reason in full, one per line. */
  why: string;
}

/** What a row says about its case; undefined when nothing suggests one. */
export function suggestedCases(hint: MessageHint | undefined): SuggestedCases | undefined {
  const [best, ...others] = hint?.suggestions ?? [];
  if (!hint || !best) return undefined;
  if (hint.clear) {
    return { codes: [best.proceeding], short: best.reasons[0]?.short ?? "", why: best.reasons.map((r) => r.text).join("\n") };
  }
  // Equal means resting on an equally strong reason; the second case always does, or the answer would be clear.
  const equal = [best, ...others.filter((s, i) => i === 0 || s.reasons[0]?.kind === best.reasons[0]?.kind)];
  return {
    codes: equal.map((s) => s.proceeding),
    short: equal.length === 2 ? "Fits both equally" : `Fits all ${equal.length} equally`,
    why: equal.map((s) => `${s.proceeding}: ${s.reasons.map((r) => r.text).join(" ")}`).join("\n"),
  };
}

/** "C1", "C1 or C3", "C1, C2 or C3". */
export const eitherCase = (codes: string[]) =>
  codes.length < 2 ? codes.join("") : `${codes.slice(0, -1).join(", ")} or ${codes[codes.length - 1]}`;

/** "COR-0032 filed in C1. Its attachments went with it." */
export const filedWords = (label: string, code: string, attachments: boolean) =>
  `${label} filed in ${code}.${attachments ? " Its attachments went with it." : ""}`;
