import { NetworkAnalysis } from "./NetworkAnalysis";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useNavigate, useSearchParams } from "react-router-dom";
import { DirectedGraph } from "@caseorg/ui/graph/DirectedGraph";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { Empty, Failure } from "./controls";
import { investigationUrl, type Investigation } from "./data";
import { EntitySearch } from "./EntitySearch";
import { entityUrl, relationshipsUrl } from "./entityData";
import { GraphEvidencePanel } from "./GraphEvidencePanel";
import { PageButtons } from "./PageButtons";
import { confidenceLabels, graphUrl, loadGraph, readGraphView, type GraphPage, type GraphView } from "./relationshipGraphData";
import type { Confidence } from "./reportData";
import { AnalysisTabs } from "./SectionTabs";

function GraphFilters({ id, view }: { id: number; view: GraphView }) {
  const navigate = useNavigate();
  const [choosing, setChoosing] = useState(false);
  const apply = (filters: GraphView) => navigate(graphUrl(id, { entity: view.entity, confidence: view.confidence, ...filters }));
  return <div className="graph-filters">
    <label>Confidence<select value={view.confidence || ""} onChange={e => apply({ confidence: e.target.value as Confidence || undefined })}>
      <option value="">All confidence levels</option>
      {Object.entries(confidenceLabels).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
    </select></label>
    <button type="button" className="secondary" aria-expanded={choosing} onClick={() => setChoosing(!choosing)}>Focus on an entity</button>
    {view.entity && <div className="compact-actions"><RefLink to={entityUrl(id, view.entity)}>Entity #{view.entity}</RefLink>
      <RefLink to={graphUrl(id, { confidence: view.confidence })}>Clear entity filter</RefLink></div>}
    {choosing && <div className="graph-entity-filter"><EntitySearch id={id} label="Focus entity" value={view.entity || 0}
      onChange={entity => { apply({ entity: entity || undefined }); setChoosing(false); }} /></div>}
  </div>;
}

function GraphResults({ id, data, view }: { id: number; data: GraphPage; view: GraphView }) {
  const navigate = useNavigate();
  const scoped = { entity: view.entity, confidence: view.confidence };
  const currentPage = { ...scoped, page: data.page };
  const pageUrl = graphUrl(id, currentPage);
  if (!data.edges.length) return <>
    <Empty title={view.entity || view.confidence || data.page > 1 ? "No relationships in this view" : "No relationships recorded"}>
      {view.entity || view.confidence || data.page > 1 ? "Change the filters or return to the full graph." : "Create a relationship with an original citation to see it here."}
    </Empty>
    <RefLink to={view.entity || view.confidence || data.page > 1 ? graphUrl(id) : relationshipsUrl(id) + "&new=1"}>
      {view.entity || view.confidence || data.page > 1 ? "Show full graph" : "New relationship"}</RefLink>
  </>;
  const nodes = data.nodes.map(n => ({ ...n, href: entityUrl(id, n.id) }));
  const labels = new Map(nodes.map(n => [n.id, n.label]));
  const edges = data.edges.map(e => ({ ...e, label: e.kind, annotation: `${confidenceLabels[e.confidence]} confidence`,
    href: graphUrl(id, { ...currentPage, edge: e.id }) }));
  const selected = edges.find(e => e.id === view.edge);
  const first = (data.page - 1) * data.page_size + 1;
  return <>
    <div className="graph-counts"><p>{data.total > data.edges.length
      ? `Relationships ${first}–${first + data.edges.length - 1} of ${data.total}`
      : `${data.total} ${data.total === 1 ? "relationship" : "relationships"}`} · {nodes.length} {nodes.length === 1 ? "entity" : "entities"} in view</p>
      <PageButtons page={data.page} size={data.page_size} total={data.total} onChange={page => navigate(graphUrl(id, { ...scoped, page }))} />
    </div>
    <div className={`graph-workspace${selected ? " has-selection" : ""}`}>
      <div className="graph-canvas">
        <DirectedGraph nodes={nodes} edges={edges} selectedEdge={selected?.id} />
        <details className="graph-table"><summary>Relationships on this page</summary>
          <div className="records-scroll"><table className="records-table">
            <thead><tr><th>From</th><th>Relationship</th><th>To</th><th>Confidence</th><th>Citations</th></tr></thead>
            <tbody>{edges.map(e => <tr key={e.id} className={selected?.id === e.id ? "graph-selected-row" : undefined}>
              <td><RefLink to={entityUrl(id, e.source)}>{labels.get(e.source)} · #{e.source}</RefLink></td>
              <td><RefLink to={e.href}>{e.kind} · #{e.id}</RefLink></td>
              <td><RefLink to={entityUrl(id, e.target)}>{labels.get(e.target)} · #{e.target}</RefLink></td>
              <td>{confidenceLabels[e.confidence]}</td><td>{e.citation_count}</td></tr>)}</tbody>
          </table></div>
        </details>
      </div>
      {selected ? <GraphEvidencePanel key={selected.id} id={id} edge={selected.id} closeUrl={pageUrl} /> :
        view.edge ? <div role="status" className="graph-hint">This relationship is unavailable on this page.{" "}
          <RefLink to={graphUrl(id, { ...scoped, edge: view.edge })}>Locate relationship</RefLink></div> :
        <p className="graph-hint">Select a relationship line or label to inspect its evidence.</p>}
    </div>
  </>;
}

export function RelationshipGraph({ investigation }: { investigation: Investigation }) {
  const id = investigation.id;
  const [params] = useSearchParams();
  const view = readGraphView(params);
  // Use the page for in-graph selection. A direct link from a record locates its current page by assertion ID.
  const request = { entity: view.entity, confidence: view.confidence, page: view.page || (view.edge ? undefined : 1),
    edge: view.page ? undefined : view.edge };
  const query = useQuery({ queryKey: ["investigations", id, "relationship-graph", request],
    queryFn: ({ signal }) => loadGraph(id, request, signal), refetchOnMount: "always", refetchOnWindowFocus: "always" });
  return <section className="reading-width relationship-graph-page" aria-label="Relationship graph workspace">
    <p className="parent-reference"><RefLink to={investigationUrl(id)}>{investigation.title}</RefLink></p>
    <header className="page-heading"><h1>Relationship graph</h1></header>
    <AnalysisTabs id={id} view="graph" />
    <GraphFilters id={id} view={view} />
    <NetworkAnalysis key={view.entity} id={id} view={view} />
    {query.isError ? <><Failure error={query.error} retry={() => void query.refetch()} />
      {(view.edge || view.entity || view.confidence) && <RefLink to={graphUrl(id)}>Show full graph</RefLink>}</> :
      query.isFetching || !query.data ? <p role="status">Opening graph…</p> :
        <GraphResults id={id} data={query.data} view={view} />}
  </section>;
}
