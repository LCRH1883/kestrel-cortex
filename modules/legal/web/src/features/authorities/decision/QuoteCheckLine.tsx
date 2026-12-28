import { CheckCircleOutlined, InfoCircleOutlined, WarningOutlined } from "@caseorg/ui/icons";
import { Button } from "antd";
import type { QuoteCheck } from "./citing";

/** Whether a quotation has the words of the copy. It tells; the person decides, and saving is never stopped. */
export function QuoteCheckLine({ check, where, onUseSource }: {
  check: QuoteCheck;
  /** "paragraph 15", "the words you selected" */
  where: string;
  /** Put the copy's wording in the box. */
  onUseSource?: (words: string) => void;
}) {
  const side = (kind: "yours" | "source") => check.parts.filter((p) => p.kind === "same" || p.kind === kind)
    .map((p, i) => (p.kind === "same" ? <span key={i}>{p.text} </span> : <span key={i}><u className="dt-differs">{p.text}</u> </span>));
  if (check.result === "same") return <p className="dt-quote-state"><CheckCircleOutlined aria-hidden /> Same words as the copy</p>;
  if (check.result === "absent") return <p className="dt-quote-state"><InfoCircleOutlined aria-hidden /> Not found in {where}</p>;
  if (check.result === "same_marked") {
    return (
      <p className="dt-quote-state">
        <CheckCircleOutlined aria-hidden />
        <span>
          Same words as the copy, apart from what you marked as left out or changed.
          {check.hides_negation && <b> What you left out or changed has “not”, “never” or “no” in it.</b>}
        </span>
      </p>
    );
  }
  return (
    <div className="dt-quote-diff">
      <p className="dt-quote-state"><WarningOutlined aria-hidden /> Differs from the copy</p>
      <dl>
        <dt>Yours</dt><dd>{side("yours")}</dd>
        <dt>The copy</dt><dd>{side("source")}</dd>
      </dl>
      {onUseSource && check.source_words && check.source_words.length <= 1000 && (
        <Button size="small" onClick={() => onUseSource(check.source_words)}>Use the copy’s words</Button>
      )}
    </div>
  );
}
