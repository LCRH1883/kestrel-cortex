import { CheckCircleOutlined, CloseCircleFilled, EyeOutlined, WarningOutlined } from "@caseorg/ui/icons";
import { STATE_WORDS, type CitationState } from "./citationWords";

const MARK = { checked: CheckCircleOutlined, to_check: EyeOutlined, needs_source: WarningOutlined, mismatch: CloseCircleFilled };

/** A shape for each state; its word is read out, unless the words beside it say the same (`silent`). */
export function StateMark({ state, silent }: { state: CitationState; silent?: boolean }) {
  const Icon = MARK[state];
  return (
    <span className={`cite-mark cite-mark--${state}`} title={silent ? undefined : STATE_WORDS[state]}>
      <Icon aria-hidden />
      {!silent && <span className="sr-only">{STATE_WORDS[state]}: </span>}
    </span>
  );
}
