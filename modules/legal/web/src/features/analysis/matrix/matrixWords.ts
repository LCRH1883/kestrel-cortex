import type { Stance } from "@caseorg/api-client/api";
import type { Gap } from "../api";

/** Short words of the issue matrix. Pure, for tests. */

/** What a party says, after its name: "Lee alleges", "Northgate denies". */
const SAYS: Record<Stance | "consents" | "opposes" | "no_position", string> = {
  alleges: "alleges",
  admits: "admits",
  denies: "denies",
  partly: "admits in part",
  no_knowledge: "does not know",
  not_answered: "has not answered",
  consents: "consents",
  opposes: "opposes",
  no_position: "takes no position",
};
export const says = (stance: keyof typeof SAYS) => SAYS[stance] ?? stance;

/** Gaps in a few words. The ones another column of the row already says are left to that column (null). */
const GAP_WORDS: Record<string, string | null> = {
  no_support: "No source yet",
  unreviewed_link: "Draft passages",
  disputed_no_contrary: "Nothing against it yet",
  element_unsupported: "Nothing shows it",
  no_authority: "No authority",
  no_elements: "Nothing to prove listed",
  no_evidence: "No evidence yet",
  no_paper: null,
  no_position: null,
  unreviewed: null,
  element_unreviewed: null,
};

/** The gaps a row shows under its text. A gap this list does not know keeps the server's words. */
export function rowGaps(gaps: Gap[]): { code: string; word: string; message: string }[] {
  return gaps.flatMap((g) => {
    const word = g.code in GAP_WORDS ? GAP_WORDS[g.code] : g.message;
    return word ? [{ code: g.code, word, message: g.message }] : [];
  });
}

const plural = (n: number, one: string) => `${n} ${n === 1 ? one : `${one}s`}`;

/** "3 uses · 2 originals · 1 origin": uses counted separately from what they come from. */
export function countLine(c: { uses: number; distinct_sources: number; origins?: number }): string {
  return [
    plural(c.uses, "use"),
    plural(c.distinct_sources, "original"),
    typeof c.origins === "number" && plural(c.origins, "origin"),
  ].filter(Boolean).join(" · ");
}

/** Which columns fit: the least looked at step aside first (the details beside the matrix show everything). */
export type MatrixColumn = "says" | "supports" | "contradicts" | "context" | "law" | "paper";
const NEEDS: [MatrixColumn, number][] = [
  ["supports", 0], ["contradicts", 0], ["says", 480], ["law", 560], ["paper", 600], ["context", 670],
];
export function columnsThatFit(width: number): Set<MatrixColumn> {
  return new Set(NEEDS.filter(([, min]) => !width || width >= min).map(([c]) => c));
}
