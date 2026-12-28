import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useNavigate, useSearchParams } from "react-router-dom";
import { api } from "@caseorg/api-client/http";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { Empty, Failure } from "./controls";
import { investigationUrl, type Investigation } from "./data";
import { entitiesPath, entitiesUrl, entityLabel, entityUrl, kindNames, loadEntities, relationshipsUrl, type EntityDetail } from "./entityData";
import { EntityEditor } from "./EntityEditor";
import { EntityMatching } from "./EntityMatching";
import { EntityProfile } from "./EntityProfile";
import { LinkedPlaces } from "./EvidenceBacklinks";
import { newPlaceUrl } from "./placeData";
import { EntityEvidence } from "./EntitySources";
import { PageButtons } from "./PageButtons";
import { RelationshipDetail, RelationshipRows } from "./Relationships";
import { RelationshipEditor } from "./RelationshipEditor";
import { AnalysisTabs } from "./SectionTabs";
import { graphUrl } from "./relationshipGraphData";

function Directory({ id }: { id: number }) {
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const rows = useQuery({ queryKey: ["investigations", id, "entities", "list", search, page], queryFn: ({ signal }) => loadEntities(id, search, page, signal) });
  return <><label className="entity-directory-search">Search entities<input type="search" maxLength={240} placeholder="Name, alias or identifier" value={search}
    onChange={e => { setSearch(e.target.value); setPage(1); }} /></label>
    {rows.isPending && <p role="status">Loading entities…</p>}
    {rows.isError && <Failure error={rows.error} retry={() => void rows.refetch()} />}
    {rows.isSuccess && (rows.data.total ? <><ul className="index-list">{rows.data.entities.map(record => <li key={record.id}><RefLink to={entityUrl(id, record.id)}>
      <span className="row-main"><strong>{record.label}</strong>
        <span>{kindNames[record.kind]} · Record #{record.id}{record.identifier && " · " + record.namespace + " " + record.identifier}</span>
      </span>{record.resolved_id !== record.id && <span className="row-meta">Matched to #{record.resolved_id}</span>}
    </RefLink></li>)}</ul><PageButtons page={page} size={rows.data.page_size} total={rows.data.total} onChange={setPage} /></>
      : <Empty title={search ? "No matching records" : "No entities yet"}>{search ? "Try another name, alias or identifier." : "Create an entity from a saved citation or a mapped public record."}</Empty>)}
  </>;
}

function EntityRecord({ id, entityId, compare, attribute, attributePage }: {
  id: number; entityId: number; compare: number; attribute: number; attributePage: number;
}) {
  const detail = useQuery({ queryKey: ["investigations", id, "entities", entityId, compare], queryFn: ({ signal }) =>
    api<EntityDetail>(entitiesPath(id) + "/" + entityId + (compare ? "?compare=" + compare : ""), { signal }) });
  if (detail.isPending) return <p role="status">Opening entity…</p>;
  if (detail.isError) return <><RefLink to={entitiesUrl(id)}>All entities</RefLink><Failure error={detail.error} retry={() => void detail.refetch()} /></>;
  const { entity, members } = detail.data;
  return <><RefLink to={entitiesUrl(id)}>All entities</RefLink>
    <section className="entity-header"><h2>{entity.label}</h2><EntityEvidence id={id} entity={entity} />
      {entity.kind === "place" && <><LinkedPlaces id={id} entity={entity.id} />
        <p><RefLink to={newPlaceUrl(id, { entity: entity.id })}>Add place to map</RefLink></p></>}
    </section>
    {members.length > 1 && <section className="text-section"><h2>Matched records</h2><ul className="entity-items">
      {members.map(member => <li key={member.id}><RefLink to={entityUrl(id, member.id)}>{entityLabel(member)}</RefLink>
        {member.id === entity.resolved_id && <span className="match-reasons">Representative record</span>}
        {member.id !== entity.id && <details className="member-evidence"><summary>View record evidence and aliases</summary>
          <EntityEvidence id={id} entity={member} />
        </details>}
      </li>)}</ul></section>}
    {!compare && <EntityProfile key={attribute + "/" + attributePage} id={id} entityId={entityId} members={members}
      selected={attribute} page={attributePage || 1} />}
    <EntityMatching id={id} data={detail.data} compare={compare} />
    <section className="text-section"><div className="section-heading"><h2>Relationships</h2>
      <div className="compact-actions"><RefLink to={graphUrl(id, { entity: entityId })}>View entity graph</RefLink>
        <RefLink to={relationshipsUrl(id) + "&new=1&source=" + entityId}>Add relationship</RefLink></div></div>
      <RelationshipRows key={entityId} id={id} entity={entityId} />
    </section>
  </>;
}

export function EntityWorkspace({ investigation, view }: { investigation: Investigation; view: "entities" | "relationships" }) {
  const id = investigation.id;
  const [params] = useSearchParams();
  const go = useNavigate();
  const param = (key: string) => { const value = Number(params.get(key)); return Number.isSafeInteger(value) && value > 0 ? value : 0; };
  const base = view === "entities" ? entitiesUrl(id) : relationshipsUrl(id);
  const title = view === "entities" ? "Entities" : "Relationships";
  const item = param(view === "entities" ? "entity" : "relationship");
  const close = () => go(base, { replace: true });
  return <div className="reading-width">
    <p className="parent-reference"><RefLink to={investigationUrl(id)}>{investigation.title}</RefLink></p>
    <header className="page-heading"><h1>{title}</h1>
      {!item && <button className="primary" onClick={() => go(base + "&new=1")}>{view === "entities" ? "New entity" : "New relationship"}</button>}
    </header>
    <AnalysisTabs id={id} view={view} />
    {view === "entities" ? (item ? <EntityRecord key={item} id={id} entityId={item} compare={param("compare")}
      attribute={param("attribute")} attributePage={param("attributePage")} /> : <Directory id={id} />)
      : item ? <RelationshipDetail key={item} id={id} linkId={item} /> : <RelationshipRows id={id} />}
    {params.has("new") && (view === "entities"
      ? <EntityEditor key={params.toString()} id={id} original={param("original")} anchor={param("anchor")} dataset={param("dataset")} row={param("row")} close={close} />
      : <RelationshipEditor key={params.toString()} id={id} source={param("source")} original={param("original")} anchor={param("anchor")} close={close} />)}
  </div>;
}
