import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Button } from "antd";
import { useEffect, useState } from "react";
import { api } from "@caseorg/api-client/api";
import { AiBox } from "@caseorg/ui/shell/parts";
import { answerWords, pollSuggestion, SUGGESTION_GIVE_UP_MS, type AskState, type Suggested } from "./pairAnswers";

/** What the AI on this computer makes of the two statements. A person asks for it, and nothing is saved until they decide. */
export function SuggestedAnswer({ base, group, first, second, suggested, busy, onAccept, onEdit, onDismiss }: {
  base: string;
  group: string;
  first: number;
  second: number;
  suggested?: Suggested;
  busy: boolean;
  onAccept: () => void;
  onEdit: () => void;
  onDismiss: () => void;
}) {
  const qc = useQueryClient();
  const [askedAt, setAskedAt] = useState<number>();
  const asked = useQuery({
    queryKey: ["suggested-answer", base, group, first, second, askedAt],
    queryFn: () => api<AskState>(`${base}/${encodeURIComponent(group)}/suggested-answer`, {
      method: "POST", body: JSON.stringify({ first, second }),
    }),
    enabled: askedAt !== undefined && !suggested,
    refetchInterval: (query) => pollSuggestion(query.state.data, askedAt ?? 0, Date.now()),
    retry: false,
  });
  const state = asked.data?.state;
  const [fetched, setFetched] = useState(false);
  useEffect(() => {
    if (state === "ready") void qc.invalidateQueries({ queryKey: [base, group] }).then(() => setFetched(true));
  }, [state, qc, base, group]);

  if (suggested) {
    return (
      <AiBox title="AI suggestion, check it" note="Read both statements before you decide. Nothing is saved until you do." actions={<>
        <Button disabled={busy} onClick={onAccept}>Accept</Button>
        <Button disabled={busy} onClick={onEdit}>Edit</Button>
        <Button disabled={busy} onClick={onDismiss}>Dismiss</Button>
      </>}>
        <span>{answerWords(suggested.answer)}</span>
      </AiBox>
    );
  }
  const reading = askedAt !== undefined && (asked.isLoading || (state === "waiting" && Date.now() - askedAt < SUGGESTION_GIVE_UP_MS));
  // Ready without a suggestion: this person, or somebody else, accepted or dismissed the one there was.
  const said = reading ? "The AI on this computer is reading both statements…"
    : askedAt === undefined || asked.isFetching ? ""
      : state !== "ready" ? "The AI has no suggestion for these two."
        : fetched ? "The AI's suggestion for these two is already decided." : "";
  return (
    <div className="cmp-ask">
      {!reading && <Button onClick={() => setAskedAt(Date.now())}>Ask AI for a suggestion</Button>}
      <span role="status" className="cl-meta">
        {said}
      </span>
    </div>
  );
}
