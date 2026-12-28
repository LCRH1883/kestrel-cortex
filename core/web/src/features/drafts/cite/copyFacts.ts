import { many, type CitationCheck, type CitationState } from "./citationWords.ts";

/** One line shown before a copy of a draft is made. */
export interface CopyFact {
  key: string;
  state: "look" | "check" | "ready";
  title: string;
  text?: string;
  /** The citations to show in the panel, or to ask for the check again. */
  link?: CitationState | "retry";
}

/** The app had no words to compare with, or did not get to them: nothing was found wrong, and nothing was found right. */
const NOT_COMPARED = new Set(["no_text", "not_compared", "source_unavailable"]);

/**
 * What the app found in the citations of the revision a copy is made of. Information only: it never holds a copy back.
 * Nothing to look at: an empty list, and nothing is shown.
 */
export function copyFacts(check: CitationCheck | undefined, revision: number, asked: { loading: boolean; failed: boolean }): CopyFact[] {
  const not = (text: string, link?: CopyFact["link"]): CopyFact[] => [{ key: "not", state: "check", title: "Not checked", text, link }];
  if (asked.failed) return not("The app could not check the citations.", "retry");
  if (asked.loading || !check) return not("The app is still comparing the citations.");
  if (check.state !== "ok" || !check.counts) return not("Citations are not counted while a source is not available here.");
  if (check.revision !== revision) return not(`This copy is of revision ${revision}. The citations were checked in revision ${check.revision}.`);

  const { counts, rows } = check;
  const skipped = rows.filter((r) => r.state === "to_check" && NOT_COMPARED.has(r.reason)).length;
  const toCheck = counts.to_check - skipped;
  const facts: CopyFact[] = [];
  if (counts.mismatch) facts.push({ key: "mismatch", state: "look", title: many(counts.mismatch, "quote does not match", "quotes do not match"), link: "mismatch" });
  if (counts.needs_source) facts.push({ key: "needs_source", state: "look", title: many(counts.needs_source, "needs a source", "need a source"), link: "needs_source" });
  if (toCheck) facts.push({ key: "to_check", state: "check", title: `${toCheck} to check`, link: "to_check" });
  if (skipped) {
    facts.push({ key: "skipped", state: "check", title: `Not checked: ${many(skipped, "citation", "citations")}`,
      text: "The app had no text to compare, or could not compare it.", link: "to_check" });
  }
  if (check.truncated) {
    facts.push({ key: "rest", state: "check", title: "Not checked: the rest of the draft", text: "The draft or its sources are too long for one check." });
  }
  if (facts.length && counts.checked) facts.push({ key: "checked", state: "ready", title: `${counts.checked} checked by the app` });
  return facts;
}
