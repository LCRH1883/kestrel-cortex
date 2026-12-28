import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Input, Radio } from "antd";
import { useId, useState, type FormEvent } from "react";
import { api } from "@caseorg/api-client/api";
import { StatusChip } from "@caseorg/ui/shell/parts";
import { formatDateTime } from "@caseorg/ui/time/zoneTime";
import type { Account } from "./accounts";
import { ANSWERS, answersFor, answerWords, pairState, suggestedFor, type Answer, type PairAnswer, type Suggested } from "./pairAnswers";
import { SuggestedAnswer } from "./SuggestedAnswer";

/** "Do these two agree?": a person answers for the two statements shown. Every answer stays; the newest one counts. */
export function PairAnswerSection({ base, group, left, right, answers, suggested: open, canSuggest }: {
  base: string;
  group: string;
  left: Account;
  right: Account;
  answers: PairAnswer[];
  suggested: Suggested[];
  /** AI suggestions are switched on for these two and may read them. */
  canSuggest: boolean;
}) {
  const ids = useId();
  const qc = useQueryClient();
  const [answer, setAnswer] = useState<Answer>();
  const [reason, setReason] = useState("");
  const given = answersFor(answers, left.id, right.id);
  const state = pairState(given);
  const refresh = () => qc.invalidateQueries({ queryKey: [base, group] });
  const suggested = suggestedFor(open, left.id, right.id);
  const [editing, setEditing] = useState<string>();
  /** A decision on the AI's suggestion goes through its own review, which saves the answer under this person's name. */
  const review = (s: Suggested, body: object) =>
    api(`${base.replace(/statement-comparisons$/, "suggestions")}/${encodeURIComponent(s.id)}/review`, {
      method: "POST", body: JSON.stringify({ revision: s.revision, ...body }),
    });
  const save = useMutation({
    mutationFn: (decision: "answer" | "accept" | "reject") => {
      if (suggested && decision !== "answer") return review(suggested, { action: decision });
      if (suggested && editing === suggested.id) return review(suggested, { action: "accept", edits: { answer, note: reason } });
      return api(`${base}/${encodeURIComponent(group)}/answers`, {
        method: "POST",
        body: JSON.stringify({
          first: left.id, second: right.id, answer, reason, quote_hashes: [left.quote_hash, right.quote_hash],
        }),
      });
    },
    onSuccess: (_, decision) => {
      if (decision === "reject") return refresh();
      setEditing(undefined);
      setAnswer(undefined);
      setReason("");
      return refresh();
    },
    // A quote changed while the page was open: show the new words; what was typed stays.
    onError: () => refresh(),
  });
  // An answer that no longer counts is listed with the earlier ones.
  const [current, earlier] = given[0] && !given[0].changed ? [given[0], given.slice(1)] : [undefined, given];
  return (
    <section className="cmp-answer" aria-labelledby={`${ids}-q`}>
      <div className="cmp-answer-head">
        <h3 id={`${ids}-q`}>Do these two agree?</h3>
        <span role="status"><StatusChip tone={state.tone} title={state.title}>{state.words}</StatusChip></span>
      </div>
      {current && <AnswerLine row={current} />}
      {(suggested || canSuggest) && (
        <SuggestedAnswer base={base} group={group} first={left.id} second={right.id} suggested={suggested} busy={save.isPending}
          onAccept={() => save.mutate("accept")}
          onDismiss={() => save.mutate("reject")}
          onEdit={() => {
            if (!suggested) return;
            setEditing(suggested.id);
            setAnswer(suggested.answer);
            setReason(suggested.note);
            document.getElementById(`${ids}-why`)?.focus();
          }} />
      )}
      <form onSubmit={(e: FormEvent) => {
        e.preventDefault();
        if (answer) save.mutate("answer");
      }}>
        <Radio.Group aria-labelledby={`${ids}-q`} name={`${ids}-answer`} value={answer} options={ANSWERS}
          onChange={(e) => setAnswer(e.target.value as Answer)} />
        <label className="cmp-label">Why (optional)
          <Input.TextArea id={`${ids}-why`} value={reason} maxLength={500} autoSize={{ minRows: 1, maxRows: 6 }}
            onChange={(e) => setReason(e.target.value)} />
        </label>
        {save.isError && <Alert type="error" showIcon title={save.error.message} />}
        <div className="cmp-answer-foot">
          <Button htmlType="submit" type="primary" disabled={!answer} loading={save.isPending}>Save answer</Button>
          <span className="cl-meta">Saved with your name and the time. It is your view, not a finding.</span>
        </div>
      </form>
      {earlier.length > 0 && (
        <details>
          <summary>Earlier answers <span className="num">{earlier.length}</span></summary>
          <ul>{earlier.map((row) => <li key={row.id}><AnswerLine row={row} named /></li>)}</ul>
        </details>
      )}
    </section>
  );
}

function AnswerLine({ row, named }: { row: PairAnswer; named?: boolean }) {
  return (
    <div className="cmp-answer-line">
      {named && <><strong>{answerWords(row.answer)}</strong>{" "}</>}
      {row.reason && <p>{row.reason}</p>}
      <span className="cl-meta">{row.by} · {formatDateTime(row.at)}{row.changed && " · a quote changed since"}</span>
    </div>
  );
}
