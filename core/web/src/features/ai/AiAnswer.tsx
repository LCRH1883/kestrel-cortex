import { formatDateTime } from "@caseorg/ui/time/zoneTime";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { copyText } from "@caseorg/ui/menus/copy";
import { StatusChip } from "@caseorg/ui/shell/parts";
import { passageText } from "@caseorg/viewers/pdf/cite";
import { App, Button } from "antd";
import { citationHref, citationLabel, inFlight, QUESTION_WORDS, scopeWords } from "./aiTabWords";
import { answerModelWords } from "./askChoice";
import { LeftOutNote } from "./LeftOutNote";
import type { AiQuestion } from "./types";

/** One question in the AI tab: its state in words and, opened, the answer with its quoted passages and who wrote it. */
export function AiAnswer({ code, q, expanded, onToggle }: { code: string; q: AiQuestion; expanded: boolean; onToggle: () => void }) {
  const failed = q.status !== "ok" && !inFlight(q.status);
  const { message } = App.useApp();
  const model = answerModelWords(q);
  const words = q.status === "no_results" && q.left_out?.length ? "Not given to the AI" : QUESTION_WORDS[q.status] ?? q.status;
  return (
    <li className="ait-q">
      <button type="button" className="ait-q-head" aria-expanded={expanded} onClick={onToggle}>
        <span className="ait-q-text">{q.question}</span>
        {q.status === "ok"
          ? <span className="ait-state">{words}</span>
          : <StatusChip tone={failed ? "bad" : "info"}>{words}</StatusChip>}
      </button>
      {expanded && (
        <div className="ait-q-body">
          {q.error_detail && failed && <p className="ait-error">{q.error_detail}</p>}
          {q.answer && <div className="ait-answer">{q.answer}</div>}
          <LeftOutNote code={code} places={q.left_out} />
          {q.citations.length > 0 && (
            <ul className="ait-cites" aria-label="Quoted passages">
              {q.citations.map((c, i) => (
                <li key={`${c.label}-${c.version}-${c.page}-${i}`}>
                  {c.quote && <blockquote>“{passageText(c)}”</blockquote>}
                  <RefLink to={citationHref(code, c)}>{citationLabel(c)}</RefLink>
                </li>
              ))}
            </ul>
          )}
          <p className="ait-copy">
            <Button type="link" size="small" onClick={() => copyText(message, q.question, "Question")}>
              Copy question
            </Button>
            {q.answer && (
              <Button type="link" size="small" onClick={() => copyText(message, q.answer, "Answer")}>
                Copy answer
              </Button>
            )}
          </p>
          <p className="ait-meta">
            {q.scope_labels?.length ? <>{scopeWords(q.scope_labels)} · </> : null}
            {q.profile_name ?? "No AI service"}
            {model ? <> · {model}</> : null} · {formatDateTime(q.created_at)}
          </p>
        </div>
      )}
    </li>
  );
}
