import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@caseorg/api-client/http";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { Failure } from "./controls";
import { originalsPath } from "./evidenceData";
import { type ResultGroup, resultKinds, resultUrl } from "./explorerData";
import { PageButtons } from "./PageButtons";
import { entitiesPath, entityLabel, entityUrl, relationshipsPath, relationshipUrl, type EntityList, type RelationshipList } from "./entityData";
import { timelinePath, timelineUrl, type TimelineList } from "./timelineData";
import { eventDateLabel } from "./timelineDates";
import { placeMapUrl, placesPath, type PlaceList } from "./placeData";

type Source = { id: number; original: number; anchor?: number };

const headings = { entities: "Entities", relationships: "Relationships", timeline: "Timeline events", places: "Map places" };
function CitingRecords({ id, original, anchor, relationship, entity, event, kind }: {
  id: number; original?: number; anchor?: number; relationship?: number; entity?: number; event?: number; kind: keyof typeof headings;
}) {
  const [page, setPage] = useState(1);
  const query = useQuery({
    queryKey: ["investigations", id, kind, "source", { original, anchor, relationship, entity, event, page }],
    queryFn: async ({ signal }) => {
      const params = new URLSearchParams({ page: String(page), page_size: "10" });
      if (original) params.set("original_id", String(original));
      if (anchor) params.set("anchor_id", String(anchor));
      if (relationship) params.set("relationship_id", String(relationship));
      if (entity) params.set("entity_id", String(entity));
      if (event) params.set("event_id", String(event));
      if (kind === "places") {
        const result = await api<PlaceList>(placesPath(id) + "?" + params, { signal });
        return { ...result, links: result.places.map(p => ({ id: p.id, url: placeMapUrl(id, p.id),
          text: `${p.title} · ${p.precision} · #${p.id}` })) };
      }
      if (kind === "timeline") {
        const result = await api<TimelineList>(timelinePath(id) + "?" + params, { signal });
        return { ...result, links: result.events.map(e => ({ id: e.id, url: timelineUrl(id, e.id),
          text: `${eventDateLabel(e)} · ${e.title} · #${e.id}` })) };
      }
      if (kind === "entities") {
        const result = await api<EntityList>(entitiesPath(id) + "?" + params, { signal });
        return { ...result, links: result.entities.map(e => ({ id: e.id, url: entityUrl(id, e.id), text: entityLabel(e) })) };
      }
      const result = await api<RelationshipList>(relationshipsPath(id) + "?" + params, { signal });
      return { ...result, links: result.relationships.map(r => ({ id: r.id, url: relationshipUrl(id, r.id),
        text: `${r.source.label} → ${r.kind} → ${r.target.label} · #${r.id}` })) };
    },
  });
  const label = headings[kind];
  if (query.isError) return <Failure error={query.error} retry={() => void query.refetch()} />;
  if (query.isFetching || !query.data) return <p role="status">Loading {label.toLowerCase()}…</p>;
  const { links, total, page_size } = query.data;
  return <section><h3>{label} ({total})</h3>
    {links.length > 0 && <ul>{links.map(link => <li key={link.id}><RefLink to={link.url}>{link.text}</RefLink></li>)}</ul>}
    {(page > 1 || page * page_size < total) && <div className="compact-actions">
      <button className="quiet" disabled={page === 1} onClick={() => setPage(page - 1)}>Previous {label.toLowerCase()}</button>
      <button className="quiet" disabled={page * page_size >= total} onClick={() => setPage(page + 1)}>Next {label.toLowerCase()}</button>
    </div>}
  </section>;
}

function usagePath({ id, original, anchor }: Source) {
  return originalsPath(id) + "/" + original + "/backlinks" + (anchor ? "?anchor_id=" + anchor : "");
}

function UsageGroup({ source, first }: { source: Source; first: ResultGroup }) {
  const [page, setPage] = useState(1);
  const { id, original, anchor } = source;
  const more = useQuery({
    queryKey: ["investigations", id, "backlinks", original, anchor, first.kind, page],
    enabled: page > 1, gcTime: 0,
    queryFn: async ({ signal }) => (await api<{ groups: ResultGroup[] }>(
      usagePath(source) + (anchor ? "&" : "?") + "kind=" + first.kind + "&page=" + page, { signal })).groups[0],
  });
  const label = resultKinds[first.kind];
  if (page > 1 && more.isError) return <Failure error={more.error} retry={() => void more.refetch()} />;
  const group = page === 1 ? first : more.data;
  if (!group) return <p role="status">Loading {label.toLowerCase()}…</p>;
  return <section>
    <h3>{label} ({group.total})</h3>
    <ul>{group.items.map(item => <li key={item.id}>
      <RefLink to={resultUrl(id, item)}>{item.title}</RefLink>
      {item.label && <span className="explorer-label"> · {item.label}</span>}
    </li>)}</ul>
    <PageButtons page={group.page} total={group.total} size={group.page_size} onChange={setPage} label={label} />
  </section>;
}

function AnalysisUsage({ source }: { source: Source }) {
  const { id, original, anchor } = source;
  const query = useQuery({
    queryKey: ["investigations", id, "backlinks", original, anchor], gcTime: 0,
    queryFn: ({ signal }) => api<{ groups: ResultGroup[] }>(usagePath(source), { signal }),
  });
  if (query.isError) return <Failure error={query.error} retry={() => void query.refetch()} />;
  if (!query.data) return <p role="status">Checking linked records…</p>;
  return <>{query.data.groups.filter(group => group.total > 0).map(group =>
    <UsageGroup key={group.kind} source={source} first={group} />)}</>;
}

export function EvidenceBacklinks(props: Source) {
  const [open, setOpen] = useState(false);
  const [whole, setWhole] = useState(false);
  const source = whole ? { ...props, anchor: undefined } : props;
  return <details className="provenance" onToggle={e => setOpen(e.currentTarget.open)}>
    <summary>Records citing this {source.anchor ? "citation" : "original"}</summary>
    {open && <div className="evidence-usage" key={source.anchor ?? 0}>
      {props.anchor && <label className="check-line"><input type="checkbox" checked={whole}
        onChange={event => setWhole(event.target.checked)} />Include all citations from this original</label>}
      <AnalysisUsage source={source} />
      <CitingRecords {...source} kind="entities" /><CitingRecords {...source} kind="relationships" />
      <CitingRecords {...source} kind="timeline" /><CitingRecords {...source} kind="places" />
    </div>}
  </details>;
}

export function RelationshipEvents({ id, relationship }: { id: number; relationship: number }) {
  const [open, setOpen] = useState(false);
  return <details className="provenance" onToggle={e => setOpen(e.currentTarget.open)}>
    <summary>Events linked to this relationship</summary>
    {open && <CitingRecords id={id} relationship={relationship} kind="timeline" />}
  </details>;
}

export function LinkedPlaces({ id, entity, event }: { id: number; entity?: number; event?: number }) {
  const [open, setOpen] = useState(false);
  return <details className="provenance" onToggle={e => setOpen(e.currentTarget.open)}>
    <summary>Places on the map</summary>
    {open && <CitingRecords id={id} entity={entity} event={event} kind="places" />}
  </details>;
}
