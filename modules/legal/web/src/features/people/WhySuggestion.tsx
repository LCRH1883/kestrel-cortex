import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Input } from "antd";
import { useState } from "react";
import { api, ApiError } from "@caseorg/api-client/api";
import { AiMark } from "@caseorg/core-web/features/ai/AiMark";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { readerUrl } from "@caseorg/ui/links/urls";
import { suggestionsKey } from "../suggestions/suggestionsApi";
import { personProfileKey } from "./summaryApi";
import { acceptWords, isWorking, readWords, sourceWords, whyPayload, type WhySuggestionState } from "./suggestedWhy";

const said = (e: unknown) => (e instanceof ApiError ? e.message : "That did not work. Try again.");

/** Whether on-device AI can be asked about this person, how far it is, and what it suggested. */
export function useWhySuggestion(code: string, partyId: number) {
  const client = useQueryClient();
  const key = ["person-why-suggestion", code, partyId] as const;
  const url = `proceedings/${encodeURIComponent(code)}/people/${partyId}/why/suggestion`;
  const [asked, setAsked] = useState(false); // an old failure is not shown again
  const found = useQuery({
    queryKey: key,
    queryFn: () => api<WhySuggestionState>(url),
    refetchInterval: (q) => (isWorking(q.state.data) ? 2000 : false),
  });
  const ask = useMutation({
    mutationFn: () => api<WhySuggestionState>(url, { method: "POST" }),
    onMutate: () => setAsked(true),
    onSuccess: (state) => client.setQueryData(key, state),
  });
  const state = found.data;
  const working = ask.isPending || isWorking(state);
  const problem = ask.isError ? said(ask.error)
    : asked && !working && !state?.suggestion && state?.run?.status === "failed" ? state.run.error : "";
  return {
    suggestion: state?.suggestion ?? null, working, problem, ask: () => ask.mutate(),
    canAsk: !!state?.can_ask && !state.suggestion && !working,
    decided: () => {
      setAsked(false);
      return Promise.all([key, personProfileKey(code, partyId), suggestionsKey(code)]
        .map((queryKey) => client.invalidateQueries({ queryKey })));
    },
  };
}

/** The suggestion under the person's own words: each sentence with the passages it rests on. Nothing is saved before
 * Accept. When there are words already it is added to them, and the button says so. */
export function WhySuggestion({ code, asking }: { code: string; asking: ReturnType<typeof useWhySuggestion> }) {
  const [edited, setEdited] = useState<string | null>(null);
  const p = asking.suggestion;
  const shown = whyPayload(p?.payload);
  const decide = useMutation({
    mutationFn: (what: "accept" | "reject") => api(`proceedings/${encodeURIComponent(code)}/ai/proposals/${p!.id}/${what}`, {
      method: "POST",
      body: JSON.stringify(what === "accept" ? { payload: { why: edited ?? shown!.why, yours: shown!.yours } } : {}),
    }),
    onSuccess: async () => {
      setEdited(null);
      await asking.decided();
    },
  });
  if (asking.working) return <p className="pw-line muted why-wait" role="status">AI on this computer is reading their passages…</p>;
  if (asking.problem) return <p className="pw-line why-wait" role="status">{asking.problem}</p>;
  if (!p || !shown) return null;
  const busy = (what: "accept" | "reject") => decide.isPending && decide.variables === what;
  return (
    <div className="why-merged" role="group" aria-label="Suggested by AI">
      <p className="pw-under"><AiMark>Suggested by AI, not saved</AiMark></p>
      {edited === null ? (
        <ul className="pw-records">
          {shown.sentences.map((s, i) => (
            <li key={i}>
              {s.text}
              <span className="pw-under">
                {s.sources.map((n) => p.citations[n]).filter(Boolean).map((c, j) => (
                  <span key={j}>{j > 0 && " · "}
                    <RefLink to={readerUrl(code, c.label!, c.version, c.page, { anchor: c.anchor_id })} title={c.quote}>{sourceWords(c)}</RefLink>
                  </span>
                ))}
              </span>
            </li>
          ))}
        </ul>
      ) : (
        <Input.TextArea autoFocus aria-label="Edit the suggestion" value={edited} maxLength={2000} readOnly={decide.isPending}
          autoSize={{ minRows: 3, maxRows: 14 }} onChange={(e) => setEdited(e.target.value)} />
      )}
      <p className="pw-under">{readWords(shown)} Open the passages and check them before you accept.</p>
      {decide.isError && (
        <Alert type="error" showIcon title={<>{said(decide.error)}{" "}
          <Button type="link" size="small" className="pw-textlink ref-link"
            onClick={() => { decide.reset(); void asking.decided(); }}>Show it again</Button></>} />
      )}
      <div className="why-buttons">
        <Button size="small" type="primary" loading={busy("accept")} disabled={decide.isPending || edited?.trim() === ""}
          onClick={() => decide.mutate("accept")}>{acceptWords(shown)}</Button>
        <Button size="small" disabled={decide.isPending} onClick={() => setEdited(edited === null ? shown.why : null)}>
          {edited === null ? "Edit" : "Undo edits"}</Button>
        <Button size="small" loading={busy("reject")} disabled={decide.isPending} onClick={() => decide.mutate("reject")}>Dismiss</Button>
      </div>
    </div>
  );
}
