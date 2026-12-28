import { StatusChip } from "@caseorg/ui/shell/parts";
import { aiWording, quoteCheckChip } from "./quoteCheck";
import "./quoteCheck.css";

/** CF7: "Matches the source", "Corrected" or "Quote not found" beside an AI quote. */
export function QuoteCheckChip({ state, scan }: { state?: string | null; scan?: boolean }) {
  const chip = quoteCheckChip(state, scan);
  if (!chip) return null;
  return <StatusChip tone={chip.tone} title={chip.hint}>{chip.words}</StatusChip>;
}

/**
 * A quote with its check: the source's wording, and the AI's own beneath it when it differed. `words` is what to show of
 * the quote; beside the AI's own wording both are shown as stored, so that they can be compared.
 */
export function CheckedQuote({ quote, words, state, scan, aiQuote }: {
  quote?: string; words?: string; state?: string | null; scan?: boolean; aiQuote?: string;
}) {
  const ai = aiWording(state, quote, aiQuote);
  return (
    <div className="qc-quote">
      <QuoteCheckChip state={state} scan={scan} />
      {state !== "not_found" && quote && <blockquote className="qc-source">{(!ai && words) || quote}</blockquote>}
      {ai && (
        <p className="qc-ai">
          <span className="qc-ai-label">{state === "not_found" ? "AI wrote (not in the source):" : "AI wrote:"}</span> <del>{ai}</del>
        </p>
      )}
    </div>
  );
}
