import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "@caseorg/api-client/http";
import { FileTextOutlined, FolderOpenOutlined } from "@caseorg/ui/icons";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { Dialog, Empty, Failure } from "./controls";
import { displayDate, investigationUrl } from "./data";
import { fileSize, originalUrl } from "./evidenceData";
import { countList, trashKey, type ErasurePlan, type TrashItem } from "./trashData";
import "./trash.css";

const itemPath = (item: TrashItem) => `trash/${item.kind}/${item.id}`;

function DeletePermanently({ item, close, done }: { item: TrashItem; close: () => void; done: (left: number) => void }) {
  const plan = useQuery({ queryKey: [...trashKey, item.kind, item.id], gcTime: 0,
    queryFn: ({ signal }) => api<ErasurePlan>(itemPath(item), { signal }) });
  const erase = useMutation({
    mutationFn: () => api<{ files_left: number }>(itemPath(item), { method: "DELETE" }),
    onSuccess: result => done(result.files_left),
  });
  const removed = plan.data ? countList(plan.data.removed) : [];
  const uncited = plan.data ? countList(plan.data.uncited) : [];
  return <Dialog title="Delete permanently?" busy={erase.isPending} close={close}>
    <p><strong>{item.title}</strong></p>
    {plan.isPending && <p role="status">Checking what depends on it…</p>}
    {plan.isError && <Failure error={plan.error} retry={() => void plan.refetch()} />}
    {plan.data && <div className="dialog-text">
      <p>This cannot be undone.</p>
      {removed.length > 0 && <><h3>{item.kind === "original" ? "Also deleted, because nothing else supports them" : "Deleted with it"}</h3>
        <ul>{removed.map(line => <li key={line}>{line}</li>)}</ul></>}
      {uncited.length > 0 && <><h3>Kept, but without this citation</h3>
        <ul>{uncited.map(line => <li key={line}>{line}</li>)}</ul></>}
      {plan.data.file_shared && <p>Another original has identical contents, so the stored file itself stays.</p>}
      <p className="muted">Backups you made earlier still contain it.</p>
    </div>}
    {erase.isError && <Failure error={erase.error} />}
    <footer className="form-actions">
      <button type="button" className="secondary" autoFocus disabled={erase.isPending} onClick={close}>Cancel</button>
      <button type="button" className="danger" disabled={!plan.data || erase.isPending} onClick={() => erase.mutate()}>
        {erase.isPending ? "Deleting…" : "Delete permanently"}</button>
    </footer>
  </Dialog>;
}

export function TrashPage() {
  const client = useQueryClient();
  const [erasing, setErasing] = useState<TrashItem | null>(null);
  const [message, setMessage] = useState<{ text: string; url?: string } | null>(null);
  const trash = useQuery({ queryKey: trashKey, refetchOnMount: "always",
    queryFn: async ({ signal }) => (await api<{ items: TrashItem[] }>("trash", { signal })).items });
  const refresh = () => {
    void client.invalidateQueries({ queryKey: trashKey, exact: true });
    void client.invalidateQueries({ queryKey: ["investigations"] });
  };
  const restore = useMutation({
    mutationFn: (item: TrashItem) => api<{ investigation: number; original?: number }>(itemPath(item) + "/restore", { method: "POST" }),
    onMutate: () => setMessage(null),
    onSuccess: (at, item) => {
      setMessage({ text: `${item.title} restored.`,
        url: at.original ? originalUrl(at.investigation, at.original) : investigationUrl(at.investigation) });
      refresh();
    },
  });
  return <div className="reading-width">
    <header className="page-heading"><h1>Trash</h1></header>
    <p className="section-lead">Items stay here until you restore them or delete them permanently.
      Anything a saved report cites cannot be deleted permanently.</p>
    {message && <p role="status" className="saved-feedback">{message.text} {message.url && <RefLink to={message.url}>Open</RefLink>}</p>}
    {restore.isError && <Failure error={restore.error} />}
    {trash.isPending && <p role="status">Opening Trash…</p>}
    {trash.isError && <Failure error={trash.error} retry={() => void trash.refetch()} />}
    {trash.data && (trash.data.length ? <ul className="index-list trash-list">{trash.data.map(item => <li key={item.kind + item.id}>
      {item.kind === "investigation" ? <FolderOpenOutlined /> : <FileTextOutlined />}
      <div className="row-main"><strong>{item.title}</strong>
        <span>{item.kind === "investigation" ? "Investigation" :
          [item.investigation, item.filename !== item.title && item.filename, fileSize(item.size ?? 0)].filter(Boolean).join(" · ")} · Moved {displayDate(item.trashed_at)}</span>
        {item.reports > 0 && <span className="trash-kept">{item.kind === "investigation"
          ? `Has ${item.reports} saved ${item.reports === 1 ? "report" : "reports"}, so it cannot be deleted permanently`
          : "Cited by a saved report, so it cannot be deleted permanently"}</span>}</div>
      <div className="compact-actions">
        <button type="button" className="secondary" disabled={restore.isPending} aria-label={`Restore ${item.title}`}
          onClick={() => restore.mutate(item)}>Restore</button>
        {!item.reports && <button type="button" className="quiet" aria-label={`Delete ${item.title} permanently`}
          onClick={() => { setMessage(null); setErasing(item); }}>Delete permanently…</button>}
      </div>
    </li>)}</ul> : <Empty title="The Trash is empty" />)}
    {erasing && <DeletePermanently item={erasing} close={() => setErasing(null)} done={left => {
      setErasing(null);
      setMessage({ text: left ? "Deleted. A stored file could not be removed from disk yet. OSINT tries again at the next permanent deletion."
        : `${erasing.title} deleted permanently.` });
      refresh();
    }} />}
  </div>;
}
