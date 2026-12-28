import "./networkAnalysis.css";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@caseorg/api-client/http";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { eventDateLabel, type EventDates } from "./timelineDates";
import { timelineUrl } from "./timelineData";
import { Failure } from "./controls";
import { EntitySearch } from "./EntitySearch";
import { entityUrl, relationshipsPath } from "./entityData";
import { graphUrl, type GraphView } from "./relationshipGraphData";

interface Edge { edge: number; source: number; target: number; kind: string }
interface Analysis {
  communities: number[][];
  edges: Record<number, Edge>;
  changes: { edge: number; at: string; action: string }[];
  more_events: boolean;
  events: (EventDates & { id: number; title: string; relationship_id: number })[];
  labels: Record<number, string>; degrees: Record<number, number>; leaders: number[]; groups: number[][];
  common?: number[]; path?: Edge[];
}

export function NetworkAnalysis({ id, view }: { id: number; view: GraphView }) {
  const [open, setOpen] = useState(false);
  const [start, setStart] = useState(view.entity || 0);
  const [end, setEnd] = useState(0);
  const params = new URLSearchParams();
  if (view.confidence) params.set("confidence", view.confidence);
  if (start && end) { params.set("start", String(start)); params.set("end", String(end)); }
  const query = useQuery({
    queryKey: ["investigations", id, "relationship-graph", "analysis", params.toString()], enabled: open, gcTime: 0,
    queryFn: ({ signal }) => api<Analysis>(relationshipsPath(id) + "/analysis?" + params, { signal }),
  });
  const data = query.data;
  const edgeLink = (key: number) => {
    const edge = data?.edges[key];
    return edge && <RefLink to={graphUrl(id, { edge: key, confidence: view.confidence })}>
      {data.labels[edge.source]} → {data.labels[edge.target]} · {edge.kind}
    </RefLink>;
  };
  const links = (ids: number[], counts = false) => ids.map(n => <li key={n}>
    <RefLink to={entityUrl(id, n)}>{data?.labels[n]} #{n}</RefLink>{counts && " · " + data?.degrees[n]}
  </li>);
  return <details className="provenance network-analysis" onToggle={e => setOpen(e.currentTarget.open)}>
    <summary>Analyse connections</summary>
    <p>Uses all pages at the selected confidence level. Connections count distinct neighbours in either direction. Arrows show the recorded direction.</p>
    {open && <div className="network-columns">
      <EntitySearch id={id} label="First entity" value={start} omit={end} onChange={setStart} />
      <EntitySearch id={id} label="Second entity" value={end} omit={start} onChange={setEnd} />
    </div>}
    {query.isError ? <Failure error={query.error} /> : query.isFetching ? <p role="status">Checking connections…</p> : data && <>
      {data.path && <><h3>Shortest path</h3>
        {data.path.length ? <ol>{data.path.map(h => <li key={h.edge}>
          <RefLink to={graphUrl(id, { edge: h.edge, confidence: view.confidence })}>
            {data.labels[h.source]} → {data.labels[h.target]} · {h.kind}
          </RefLink>
        </li>)}</ol> : <p>No connecting path.</p>}
        <h3>Common connections ({data.common?.length})</h3><ul>{links(data.common || [])}</ul></>}
      <h3>Suggested communities ({data.communities.length})</h3>
      <p>Groups favour dense connections within the group. Membership is a lead to check against evidence.</p>
      {data.communities.map((group, index) => <details key={group[0]}>
        <summary>Group {index + 1} · {group.length} entities · {data.labels[group[0]]}</summary>
        <ul>{links(group)}</ul>
      </details>)}
      <details>
        <summary>Relationship timeline · {data.events.length} dated events</summary>
        <p>Events linked to visible relationships, ordered by start date. {data.more_events && "Showing the first 200."}</p>
        <ol>{data.events.map(event => <li key={event.id}>{eventDateLabel(event)} ·{" "}
          <RefLink to={timelineUrl(id, event.id)}>{event.title}</RefLink> · {edgeLink(event.relationship_id)}
        </li>)}</ol>
        <h3>Recent analyst changes</h3>
        <p>Up to 50 actions since local logging began. Links open the current assertion.</p>
        <ul>{data.changes.map((entry, i) => <li key={i}>{new Date(entry.at).toLocaleString()} ·{" "}
          {entry.action.startsWith("Create") ? "Recorded" : entry.action.replace(" · relationships", "")} · {edgeLink(entry.edge)}</li>)}</ul>
      </details>
      <div className="network-columns"><div><h3>Most connected</h3><ol>{links(data.leaders, true)}</ol></div>
        <div><h3>Connected groups ({data.groups.length})</h3>
          {data.groups.map(group => <details key={group[0]}><summary>{data.labels[group[0]]} · {group.length} entities</summary>
            <ul>{links(group)}</ul></details>)}</div>
      </div>
    </>}
  </details>;
}
