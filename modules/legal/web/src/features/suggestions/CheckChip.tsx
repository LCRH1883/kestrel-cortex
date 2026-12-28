import { worstQuoteCheck } from "@caseorg/core-web/features/ai/quoteCheck";
import { QuoteCheckChip } from "@caseorg/core-web/features/ai/QuoteCheckChip";
import { StatusChip } from "@caseorg/ui/shell/parts";
import { checksChip } from "./checkWords";
import { citationWords, type SuggestionRow } from "./suggestionWords";
import { trayFromScan, trayQuoteStates } from "./trayWords";

/**
 * The one chip of a row's checks. First what stops it from being accepted (a quote not found, a citation problem), then
 * how many things to check, then that its quote or citations were found. "Nothing" is plain text: it is not a tick.
 */
export function CheckChip({ row }: { row: SuggestionRow }) {
  const quote = worstQuoteCheck(trayQuoteStates(row));
  const cited = citationWords(row);
  const checks = checksChip(row.checks);
  if (quote === "not_found") return <QuoteCheckChip state={quote} />;
  if (cited && !cited.ok) return <StatusChip tone="warn">{cited.words}</StatusChip>;
  if (checks?.found) return <StatusChip tone={checks.tone}>{checks.words}</StatusChip>;
  if (cited) return <StatusChip tone="ok">{cited.words}</StatusChip>;
  if (quote) return <QuoteCheckChip state={quote} scan={trayFromScan(row)} />;
  return checks && <span className="sgi-quiet">{checks.words}</span>;
}
