import { useEffect, useLayoutEffect, useRef } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "@caseorg/api-client/http";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { Failure } from "./controls";
import { relationshipsPath, relationshipUrl, type Relationship } from "./entityData";
import { RelationshipEvidence } from "./RelationshipEvidence";

export function GraphEvidencePanel({ id, edge, closeUrl }: { id: number; edge: number; closeUrl: string }) {
  const heading = useRef<HTMLHeadingElement>(null);
  const revealed = useRef(false);
  const cache = useQueryClient();
  const record = useQuery({
    queryKey: ["investigations", id, "relationships", edge],
    queryFn: ({ signal }) => api<Relationship>(relationshipsPath(id) + "/" + edge, { signal }),
    refetchOnMount: "always", refetchOnWindowFocus: "always",
  });
  useEffect(() => {
    // A grant or file can change after the graph was opened.
    if (record.error instanceof ApiError && [404, 409].includes(record.error.status)) {
      void cache.invalidateQueries({ queryKey: ["investigations", id, "relationship-graph"] });
    }
  }, [cache, id, record.error]);
  useEffect(() => {
    heading.current?.focus({ preventScroll: true });
  }, [edge]);
  useLayoutEffect(() => {
    if (revealed.current || record.isPending || record.isFetching) return;
    revealed.current = true;
    // On a stacked layout the loading placeholder is too short to scroll the evidence into view.
    if (window.matchMedia("(max-width: 1050px)").matches) heading.current?.scrollIntoView({ block: "start" });
  }, [record.isPending, record.isFetching]);
  return <aside className="graph-evidence" aria-label="Relationship evidence">
    <div className="graph-panel-heading"><h2 ref={heading} tabIndex={-1}>Relationship #{edge}</h2>
      <RefLink to={closeUrl}>Close evidence</RefLink></div>
    {record.isError ? <Failure error={record.error} retry={() => void record.refetch()} /> :
      record.isFetching || !record.data ? <p role="status">Checking original evidence…</p> :
        <><RelationshipEvidence id={id} relationship={record.data} />
          <RefLink to={relationshipUrl(id, edge)}>Open relationship record</RefLink></>}
  </aside>;
}
