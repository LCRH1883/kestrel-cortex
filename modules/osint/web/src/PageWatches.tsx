import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "@caseorg/api-client/http";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { submit } from "./data";
import { Failure } from "./controls";
import { originalUrl } from "./evidenceData";
import { comparisonUrl } from "./fileComparisonData";

interface Watch {
  source: number; title: string; url: string; latest: number; before: number;
  interval: number; checked: string | null; due: string; active: boolean; changed: boolean; error: string;
}

const path = (id: number) => "investigations/" + id + "/watches";

function WatchRow({ id, source, row, url }: { id: number; source: number; row?: Watch; url?: string }) {
  const cache = useQueryClient();
  const [interval, setInterval] = useState(row?.interval || 24);
  const save = useMutation({
    mutationFn: (action: string) => submit(path(id) + "/" + source, "POST", { action, interval, latest: row?.latest }),
    onSuccess: () => { void cache.invalidateQueries({ queryKey: ["investigations", id, "watches"] }); },
  });
  return <div>
    {row && <>
      <p className="muted">{row.active ? (row.interval === 24 ? "Daily" : "Weekly") : "Paused"}
        {row.checked && " · Last check " + new Date(row.checked).toLocaleString()}
        {row.active && (Date.parse(row.due) <= Date.now() ? " · Check queued" : " · Next " + new Date(row.due).toLocaleString())}</p>
      {row.error && <p role="alert">{row.error}</p>}
      {row.latest !== source && <div className="compact-actions">
        {row.changed && <strong>Change to review</strong>}
        <RefLink to={originalUrl(id, row.latest)}>Latest snapshot</RefLink>
        <RefLink to={comparisonUrl(id, row.before, row.latest)}>Compare versions</RefLink>
        {row.changed && <button className="secondary" disabled={save.isPending} onClick={() => save.mutate("review")}>Mark reviewed</button>}
      </div>}
    </>}
    {row?.active ? <div className="compact-actions">
      <button className="secondary" disabled={save.isPending} onClick={() => save.mutate("check")}>Check now</button>
      <button className="quiet" disabled={save.isPending} onClick={() => save.mutate("pause")}>Pause monitoring</button>
    </div> : <details className="provenance">
      <summary>{row ? "Manage monitoring" : "Monitor this page"}</summary>
      <p style={{ overflowWrap: "anywhere" }}><strong>{row?.url || url}</strong></p>
      <p>Only monitor public pages you have permission to check. Your computer will request this URL now and on schedule while the server runs. The publisher can see these requests. No cookies, scripts or redirects.</p>
      <p>Changes to the HTML save a new private snapshot. The first check may differ from the browser’s rendered page.</p>
      <div className="compact-actions">
        <label>Check<select value={interval} onChange={e => setInterval(Number(e.target.value))}>
          <option value={24}>Daily</option><option value={168}>Weekly</option>
        </select></label>
        <button className="secondary" disabled={save.isPending} onClick={() => save.mutate("enable")}>{row ? "Resume monitoring" : "Start monitoring"}</button>
        {row && <button className="quiet" disabled={save.isPending} onClick={() => save.mutate("remove")}>Remove monitor and keep evidence</button>}
      </div>
    </details>}
    {save.isError && <Failure error={save.error} />}
  </div>;
}

export function PageWatches({ id, source, url }: { id: number; source?: number; url?: string }) {
  const items = useQuery({
    queryKey: ["investigations", id, "watches"], gcTime: 0,
    queryFn: ({ signal }) => api<Watch[]>(path(id), { signal }),
    refetchInterval: q => q.state.data?.some(w => w.active && Date.parse(w.due) <= Date.now()) ? 3000 : 30000,
  });
  if (items.isError) return <Failure error={items.error} retry={() => void items.refetch()} />;
  if (!items.data) return null;
  if (source) return <WatchRow id={id} source={source} url={url} row={items.data.find(r => r.source === source)} />;
  if (!items.data.length) return null;
  return <section className="dashboard-work">
    <h2>Monitored pages · {items.data.filter(w => w.changed).length} to review</h2>
    <ul className="dashboard-list">{items.data.map(row => <li key={row.source}>
      <RefLink to={originalUrl(id, row.source)}>{row.title || row.url}</RefLink>
      <WatchRow id={id} source={row.source} row={row} />
    </li>)}</ul>
  </section>;
}
