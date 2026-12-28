import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@caseorg/api-client/http";
import { Failure } from "./controls";

interface Entry {
  id: number; action: string; investigation_id: number; references: Record<string, number>; recorded_at: string;
}

export function AuditLog({ id }: { id?: number }) {
  const [open, setOpen] = useState(false);
  const [before, setBefore] = useState(0);
  const path = (id ? "investigations/" + id + "/" : "") + "audit?before=" + before;
  const log = useQuery({
    queryKey: ["investigations", id, "audit", before], enabled: open, gcTime: 0, refetchOnWindowFocus: "always",
    queryFn: ({ signal }) => api<{ items: Entry[]; more: boolean }>(path, { signal }),
  });
  return <details className="provenance" onToggle={e => setOpen(e.currentTarget.open)}>
    <summary>{id ? "Investigation audit log" : "Workspace audit log"}</summary>
    <p>Local action receipts for your account. Numbers identify records even after deletion. Downloads record requests.</p>
    {open && log.isFetching && <p role="status">Checking history…</p>}
    {open && log.isError && <Failure error={log.error} />}
    {open && !log.isFetching && log.isSuccess && <>
      <div className="compact-actions">
        <button onClick={() => before ? setBefore(0) : void log.refetch()}>Latest actions</button>
        {log.data.more && <button onClick={() => setBefore(log.data.items[log.data.items.length - 1].id)}>Older actions</button>}
      </div>
      {!log.data.items.length && <p>No actions recorded.</p>}
      <ul className="dashboard-list">{log.data.items.map(item => <li key={item.id}>
        <time dateTime={item.recorded_at}>{new Date(item.recorded_at).toLocaleString()}</time>
        {!id && " · Investigation #" + item.investigation_id} · <strong>{item.action}</strong>
        {Object.entries(item.references).map(([key, value]) => <span key={key}> · {key.replace(/_id$/, "").replaceAll("_", " ")} #{value}</span>)}
      </li>)}</ul>
    </>}
  </details>;
}
