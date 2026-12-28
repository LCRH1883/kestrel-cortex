/**
 * CF7: the quote check on an AI suggestion's quote, as a status chip: a mark and a word, never colour alone.
 * The server decides the state (caseorg_core/citations/quote_check.py); this only words it. Pure, for node --test.
 */

export type QuoteCheckState = "matches" | "corrected" | "not_found";

export interface QuoteCheckChip {
  state: QuoteCheckState;
  tone: "ok" | "warn" | "bad" | "neutral";
  words: string;
  /** Longer words for a tooltip or a screen reader. */
  hint: string;
}

const CHECK_PAGE = "The computer read the source's text from a picture of the page and can misread letters and numbers. Compare the words with the page.";

const CHIPS: Record<QuoteCheckState, QuoteCheckChip> = {
  matches: { state: "matches", tone: "ok", words: "Matches the source", hint: "The quote is the source's own wording." },
  corrected: {
    state: "corrected",
    tone: "warn",
    words: "Corrected",
    hint: "The AI's wording differed slightly. The source's wording is used; the AI's is shown below it.",
  },
  not_found: {
    state: "not_found",
    tone: "bad",
    words: "Quote not found",
    hint: "These words are not in the cited source, so this cannot be accepted.",
  },
};

/**
 * The chip for a citation's state, or null when the quote was not checked (older suggestions, no text yet). A match with
 * text read from a scan is not a tick: the text itself may be wrong.
 */
export function quoteCheckChip(state: string | null | undefined, scan = false): QuoteCheckChip | null {
  if (!state || !(state in CHIPS)) return null;
  const chip = CHIPS[state as QuoteCheckState];
  if (!scan || state === "not_found") return chip;
  return state === "matches"
    ? { state, tone: "neutral", words: "Matches the scan's text", hint: CHECK_PAGE }
    : { ...chip, hint: `${chip.hint} ${CHECK_PAGE}` };
}

/** The worst state among a suggestion's quotes, for one chip on a row: not found, then corrected, then matches. */
export function worstQuoteCheck(states: (string | null | undefined)[]): QuoteCheckState | null {
  const known = states.filter((s): s is QuoteCheckState => !!s && s in CHIPS);
  if (known.includes("not_found")) return "not_found";
  if (known.includes("corrected")) return "corrected";
  return known.length ? "matches" : null;
}

/** The AI's own wording to show under a corrected quote ("" when there is nothing different to show). */
export function aiWording(state: string | null | undefined, quote: string | undefined, aiQuote: string | undefined): string {
  if (!aiQuote || state === "matches") return "";
  return aiQuote.trim() === (quote ?? "").trim() ? "" : aiQuote;
}
