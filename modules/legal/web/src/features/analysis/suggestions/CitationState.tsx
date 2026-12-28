import { StatusChip } from "@caseorg/ui/shell/parts";
import { citationsText } from "./api";

/** Whether a suggestion's citations were found: a mark and words. */
export function CitationState({ s }: { s: { citations_ok: boolean; problem_count: number } }) {
  return <StatusChip tone={s.citations_ok && s.problem_count === 0 ? "ok" : "warn"}>{citationsText(s)}</StatusChip>;
}
