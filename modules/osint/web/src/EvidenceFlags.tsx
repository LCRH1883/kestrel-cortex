import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, apiDelete } from "@caseorg/api-client/http";
import { FlagOutlined } from "@caseorg/ui/icons";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { Dialog, Failure } from "./controls";
import { displayDate, submit } from "./data";
import { originalUrl } from "./evidenceData";
import { localDay, reviewKey, reviewPath, reviewUrl, type EvidenceFlag } from "./reviewData";

export function useEvidenceFlags(id: number, originalId: number) {
  return useQuery({
    queryKey: [...reviewKey(id), "flags", originalId], gcTime: 0,
    queryFn: async ({ signal }) => {
      const data = await api<{ flags: EvidenceFlag[] }>(`${reviewPath(id)}/flags?original_id=${originalId}`, { signal });
      return new Map(data.flags.map(flag => [flag.anchor_id, flag]));
    },
  });
}

interface FlagTarget {
  id: number; original: number; anchor?: number; flag?: EvidenceFlag;
}

function FlagDialog({ id, original, anchor, flag, close }: FlagTarget & { close: () => void }) {
  const [confirm, setConfirm] = useState(false);
  const cache = useQueryClient();
  const path = reviewPath(id) + "/flags";
  const change = useMutation({
    mutationFn: async (fields: object | "remove") => {
      if (fields === "remove") {
        if (!flag) throw new Error("This flag is unavailable.");
        return apiDelete(`${path}/${flag.id}?revision=${flag.revision}`);
      }
      return submit<EvidenceFlag>(path, "POST", fields);
    },
    onSuccess: async () => {
      void cache.invalidateQueries({ queryKey: ["investigations", id, "backlinks", original] });
      await cache.invalidateQueries({ queryKey: reviewKey(id) });
      close();
    },
  });
  const busy = change.isPending;
  function store(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    change.mutate({
      original_id: original, anchor_id: anchor ?? null, revision: flag?.revision, note: form.get("note"),
      due_on: form.get("date") || null, completed: form.has("completed"),
    });
  }
  return <Dialog title={confirm ? "Remove flag?" : flag ? "Edit review flag" : anchor ? "Flag citation" : "Flag original"}
    close={close} busy={busy}>
    {confirm ? <>
      <p>This removes your flag, reminder and private note. The original and its citations stay in place.</p>
      <div className="form-actions"><button className="secondary" disabled={busy} onClick={() => setConfirm(false)}>Back</button>
        <button className="danger" disabled={busy} onClick={() => change.mutate("remove")}>Remove flag</button></div>
    </> : <form onSubmit={store}>
      <label>Private note<textarea autoFocus name="note" rows={3} maxLength={1200} defaultValue={flag?.note}
        placeholder="What do you want to verify?" /></label>
      <label>Follow up on<input type="date" name="date" defaultValue={flag?.due_on || ""} /></label>
      <p className="field-hint">Optional. A reminder appears in Review on this date.</p>
      {flag && <label className="check-line"><input type="checkbox" name="completed" defaultChecked={!!flag.completed_at} />Review completed</label>}
      <p className="muted">Only you can see this flag in <RefLink to={reviewUrl(id) + "?view=queues&queue=flags"}>Flagged evidence</RefLink>.</p>
      <footer className="form-actions">
        {flag && <button type="button" className="quiet" disabled={busy} onClick={() => setConfirm(true)}>Remove</button>}
        <button type="button" className="secondary" disabled={busy} onClick={close}>Cancel</button>
        <button className="primary" disabled={busy}>{busy ? "Saving…" : "Save flag"}</button>
      </footer>
    </form>}
    {change.isError && <Failure error={change.error} />}
  </Dialog>;
}

export function FlagButton(props: FlagTarget) {
  const [opened, setOpened] = useState(false);
  const [snapshot, setSnapshot] = useState<EvidenceFlag>();
  const { flag, anchor } = props;
  const label = flag ? flag.completed_at ? "Reviewed" : "Flagged" : anchor ? "Flag citation" : "Flag original";
  return <>
    <button className={flag ? "secondary" : "quiet"} type="button" onClick={() => { setSnapshot(flag); setOpened(true); }}>
      <FlagOutlined />{label}</button>
    {opened && <FlagDialog {...props} flag={snapshot} close={() => setOpened(false)} />}
  </>;
}

export function FlagRow({ id, item }: { id: number; item: EvidenceFlag }) {
  const [editing, setEditing] = useState<EvidenceFlag>();
  const cache = useQueryClient();
  const complete = useMutation({
    mutationFn: () => submit<EvidenceFlag>(reviewPath(id) + "/flags", "POST", {
      original_id: item.original_id, anchor_id: item.anchor_id, revision: item.revision,
      note: item.note, due_on: item.due_on, completed: !item.completed_at,
    }),
    onSuccess: () => {
      void cache.invalidateQueries({ queryKey: ["investigations", id, "backlinks", item.original_id] });
      return cache.invalidateQueries({ queryKey: reviewKey(id) });
    },
  });
  return <li>
    <div className="section-heading">
      <h3><RefLink to={originalUrl(id, item.original_id, item.anchor_id ?? undefined)}>{item.title}</RefLink></h3>
      {item.completed_at ? <span className="row-meta">Completed {displayDate(item.completed_at)}</span> :
        item.due_on && <span className={item.due_on <= localDay() ? "match-due" : "muted"}>Due {item.due_on}</span>}
    </div>
    <p className="muted">{item.locator} · Version {item.version}</p>
    {item.note && <p className="preserve">{item.note}</p>}
    <div className="compact-actions">
      <button type="button" className="secondary" disabled={complete.isPending} onClick={() => complete.mutate()}>
        {item.completed_at ? "Reopen flag" : "Mark complete"}</button>
      <button type="button" className="quiet" disabled={complete.isPending} onClick={() => setEditing(item)}>Edit flag</button>
    </div>
    {complete.isError && <Failure error={complete.error} />}
    {editing && <FlagDialog id={id} original={item.original_id} anchor={item.anchor_id ?? undefined}
      flag={editing} close={() => setEditing(undefined)} />}
  </li>;
}
