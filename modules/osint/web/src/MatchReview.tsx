import { useRef, useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { api } from "@caseorg/api-client/http";
import { Dialog, Failure } from "./controls";
import { submit } from "./data";
import { originalsKey, type Anchor } from "./evidenceData";
import { analysisUrl } from "./reportData";
import { evidenceUrl, matchStates, reviewKey, reviewPath, type Decision, type Match, type MatchDetail } from "./reviewData";

export function useDecide(id: number, saved: (count: number) => void) {
  const cache = useQueryClient();
  return useMutation({
    mutationFn: ({ rows, state, note, follow_up_on }: {
      rows: Match[]; state: Decision; note?: string; follow_up_on?: string | null;
    }) => submit<{ updated: number }>(reviewPath(id) + "/decisions", "POST", {
      hits: rows.map(({ id, revision }) => ({ id, revision })), state, note, follow_up_on,
    }),
    onSuccess: async ({ updated }) => {
      saved(updated);
      await cache.invalidateQueries({ queryKey: reviewKey(id) });
    },
  });
}

function MatchForm({ id, row, busy, setBusy, next, close }: {
  id: number; row: MatchDetail; busy: boolean; setBusy: (value: boolean) => void;
  next?: () => void; close: () => void;
}) {
  const navigate = useNavigate();
  const cache = useQueryClient();
  const [state, setState] = useState<Decision>(row.state === "existing" || row.state === "new" ? "reviewed" : row.state);
  const advance = useRef(false);
  const decision = useDecide(id, () => advance.current && next ? next() : close());
  const context = row.context;
  const cite = useMutation({
    mutationFn: () => submit<Anchor>(`${reviewPath(id)}/matches/${row.id}/cite`, "POST", {}),
    onSuccess: anchor => {
      void cache.invalidateQueries({ queryKey: [...originalsKey(id), row.original_id, "anchors"] });
      navigate(`${analysisUrl(id, "findings")}&new=1&original=${row.original_id}&anchor=${anchor.id}`);
    },
    onSettled: () => setBusy(false),
  });
  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    advance.current = (event.nativeEvent as SubmitEvent).submitter?.getAttribute("value") === "next";
    setBusy(true);
    decision.mutate({ rows: [row], state, note: String(form.get("note")), follow_up_on: String(form.get("date") || "") || null },
      { onSettled: () => setBusy(false) });
  }
  const citation = context.kind === "file" ? "Use entire file in a finding" :
    context.kind === "text" ? "Use passage in a finding" : "Use cell in a finding";
  return <>
    <h3 className="preserve">{row.title}</h3>
    <p className="muted preserve">{row.name} · {context.location} · Version {row.version}</p>
    <blockquote className="match-excerpt">{context.truncated_start && "…"}{context.before}<mark>{context.match}</mark>{context.after}{context.truncated_end && "…"}</blockquote>
    <details className="match-receipt"><summary>Verified original</summary><p>{row.filename}</p><code>SHA-256 · {row.sha256}</code></details>
    <div className="compact-actions">
      <RefLink to={evidenceUrl(id, row)}>{context.kind === "media" ? "Open at this moment" : "Open original"}</RefLink>
      {context.can_cite && <button className="secondary" type="button" disabled={busy} onClick={() => {
        setBusy(true); cite.mutate();
      }}>{citation}</button>}
    </div>
    {!context.can_cite && <p className="muted">{context.kind === "media"
      ? "Check the audio before citing this moment. Machine transcripts can contain errors."
      : "Open the record to choose a shorter field to cite."}</p>}
    {cite.isError && <Failure error={cite.error} />}
    <form className="review-form" onSubmit={save}>
      <label>Decision<select value={state} onChange={e => setState(e.target.value as Decision)}>
        <option value="reviewed">Reviewed</option><option value="following">Follow up</option>
        <option value="dismissed">Dismiss</option><option value="new">Return to New</option>
      </select></label>
      {state === "following" && <label>Follow up on<input type="date" name="date" defaultValue={row.follow_up_on || ""} /></label>}
      <label>Private review note<textarea name="note" rows={3} maxLength={1200} defaultValue={row.note}
        placeholder="What needs checking?" /></label>
      {decision.isError && <Failure error={decision.error} />}
      <div className="form-actions"><button type="button" className="secondary" onClick={close} disabled={busy}>Cancel</button>
        <button type="submit" className={next ? "secondary" : "primary"} disabled={busy}>{decision.isPending ? "Saving…" : "Save review"}</button>
        {next && <button type="submit" className="primary" value="next" disabled={busy}>Save and next</button>}</div>
    </form>
  </>;
}

export function MatchReview({ id, hit, next, close }: {
  id: number; hit: Match; next?: () => void; close: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const detail = useQuery({
    queryKey: [...reviewKey(id), "match", hit.id, hit.revision],
    queryFn: ({ signal }) => api<MatchDetail>(`${reviewPath(id)}/matches/${hit.id}`, { signal }),
    gcTime: 0, refetchOnWindowFocus: false,
  });
  return <Dialog title={detail.isSuccess ? `Review match · ${matchStates[detail.data.state]}` : "Review match"} busy={busy} close={close}>
    {detail.isPending && <p role="status">Verifying the preserved original…</p>}
    {detail.isError && <Failure error={detail.error} retry={() => void detail.refetch()} />}
    {detail.isSuccess && <MatchForm key={detail.data.revision} id={id} row={detail.data} busy={busy} setBusy={setBusy}
      next={next} close={close} />}
  </Dialog>;
}
