import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { api } from "@caseorg/api-client/http";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { Dialog, Empty, Failure } from "./controls";
import { relationshipUrl, relationshipsUrl, relationshipsPath, type Relationship, type RelationshipList } from "./entityData";
import { graphUrl } from "./relationshipGraphData";
import { RelationshipEvidence } from "./RelationshipEvidence";
import { RelationshipEditor } from "./RelationshipEditor";

import { PageButtons } from "./PageButtons";

export function RelationshipRows({ id, entity }: { id: number; entity?: number }) {
  const [page, setPage] = useState(1);
  const result = useQuery({ queryKey: ["investigations", id, "relationships", { entity, page }], queryFn: ({ signal }) =>
    api<RelationshipList>(relationshipsPath(id) + "?page_size=25&page=" + page + (entity ? "&entity_id=" + entity : ""), { signal }) });
  if (result.isPending) return <p role="status">Loading relationships…</p>;
  if (result.isError) return <Failure error={result.error} retry={() => void result.refetch()} />;
  if (!result.data.total) return <Empty title="No relationships recorded">Connect two entities with a citation to original evidence.</Empty>;
  return <><ul className="index-list">{result.data.relationships.map(link => <li key={link.id}>
    <RefLink to={relationshipUrl(id, link.id)}><span className="row-main"><strong>{link.source.label} → {link.kind} → {link.target.label}</strong>
      <span>#{link.source.id} → #{link.target.id} · {link.citations.length} {link.citations.length === 1 ? "citation" : "citations"} · Confidence · {link.confidence}</span>
      {link.within_same_entity && <span>Both records currently resolve to one entity</span>}
    </span></RefLink>
  </li>)}</ul><PageButtons page={page} total={result.data.total} size={result.data.page_size} onChange={setPage} /></>;
}

export function RelationshipDetail({ id, linkId }: { id: number; linkId: number }) {
  const [action, setAction] = useState<"edit" | "retract" | null>(null);
  const go = useNavigate();
  const cache = useQueryClient();
  const path = relationshipsPath(id) + "/" + linkId;
  const query = useQuery({ queryKey: ["investigations", id, "relationships", linkId], queryFn: ({ signal }) => api<Relationship>(path, { signal }) });
  const remove = useMutation({
    mutationFn: () => api<void>(path, { method: "DELETE" }),
    onSuccess: () => { go(relationshipsUrl(id), { replace: true }); void cache.invalidateQueries({ queryKey: ["investigations", id] }); },
  });
  if (query.isPending) return <p role="status">Opening relationship…</p>;
  if (query.isError) return <Failure error={query.error} retry={() => void query.refetch()} />;
  const r = query.data;
  return <>
    <div className="compact-actions"><RefLink to={relationshipsUrl(id)}>All relationships</RefLink>
      <RefLink to={graphUrl(id, { edge: r.id })}>Show in graph</RefLink></div>
    <div className="relation-heading"><h2>Relationship #{r.id}</h2>
      <RelationshipEvidence id={id} relationship={r} />
    </div>
    <div className="compact-actions"><button className="secondary" onClick={() => setAction("edit")}>Edit relationship</button>
      <button className="quiet" onClick={() => setAction("retract")}>Retract relationship</button></div>
    {action === "edit" && <RelationshipEditor id={id} existing={r} close={() => setAction(null)} />}
    {action === "retract" && <Dialog title="Retract relationship?" close={() => setAction(null)} busy={remove.isPending}>
      <p>Remove the assertion that {r.source.label} {r.kind} {r.target.label} from this investigation?</p>
      {remove.isError && <Failure error={remove.error} />}
      <div className="form-actions"><button className="secondary" disabled={remove.isPending} onClick={() => setAction(null)}>Cancel</button>
        <button className="danger" disabled={remove.isPending} onClick={() => remove.mutate()}>Retract</button></div>
    </Dialog>}
  </>;
}
