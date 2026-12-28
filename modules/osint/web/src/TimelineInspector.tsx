import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { api, ApiError } from "@caseorg/api-client/http";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { CitedOriginals } from "./CitedOriginals";
import { LinkedPlaces } from "./EvidenceBacklinks";
import { newPlaceUrl } from "./placeData";
import { Dialog, Failure } from "./controls";
import { relationshipUrl } from "./entityData";
import { eventDateLabel } from "./timelineDates";
import { timelineKey, timelinePath, timelineUrl, type TimelineDetail } from "./timelineData";

export function TimelineInspector({ id, eventId, page }: { id: number; eventId: number; page: number }) {
  const [retracting, setRetracting] = useState(false);
  const heading = useRef<HTMLHeadingElement>(null);
  const revealed = useRef(false);
  const cache = useQueryClient();
  const navigate = useNavigate();
  const path = timelinePath(id) + "/" + eventId;
  const event = useQuery({ queryKey: [...timelineKey(id), "event", eventId], queryFn: ({ signal }) => api<TimelineDetail>(path, { signal }),
    refetchOnMount: "always", refetchOnWindowFocus: "always" });
  const remove = useMutation({ mutationFn: () => api<void>(path, { method: "DELETE" }), onSuccess: () => {
    navigate(timelineUrl(id, undefined, page), { replace: true });
    void cache.invalidateQueries({ queryKey: ["investigations", id] });
  } });
  useEffect(() => {
    if (event.error instanceof ApiError && [404, 409].includes(event.error.status))
      void cache.invalidateQueries({ queryKey: [...timelineKey(id), "list"] });
  }, [cache, id, event.error]);
  useLayoutEffect(() => {
    if (revealed.current || event.isFetching || event.isPending) return;
    revealed.current = true;
    heading.current?.focus({ preventScroll: true });
    if (window.matchMedia("(max-width: 980px)").matches) heading.current?.scrollIntoView({ block: "start" });
  }, [event.isFetching, event.isPending]);
  const data = event.data;
  return <aside className="timeline-inspector" aria-label="Event evidence">
    <div className="timeline-panel-header"><h2 ref={heading} tabIndex={-1}>
      {event.isSuccess && !event.isFetching ? data?.title : "Event evidence"}</h2>
      <RefLink to={timelineUrl(id, undefined, page)}>Close evidence</RefLink></div>
    {event.isError ? <Failure error={event.error} retry={() => void event.refetch()} /> :
      !data || event.isFetching ? <p role="status">Checking original evidence…</p> :
        <><p className="timeline-panel-date">{eventDateLabel(data)}</p>
          <p className="metadata">Confidence · {data.confidence}</p>
          {data.note && <p className="preserve">{data.note}</p>}
          {data.relationship_id && <p><RefLink to={relationshipUrl(id, data.relationship_id)}>Relationship #{data.relationship_id}</RefLink></p>}
          <CitedOriginals id={id} citations={data.citations} />
          <LinkedPlaces id={id} event={data.id} />
          <p><RefLink to={newPlaceUrl(id, { event: data.id })}>Add place to map</RefLink></p>
          <div className="compact-actions"><button className="secondary" onClick={() => navigate(timelineUrl(id, eventId, page) + "&edit=1")}>Edit event</button>
            <button className="quiet" onClick={() => setRetracting(true)}>Retract event</button></div>
        </>}
    {retracting && data && event.isSuccess && <Dialog title="Retract event?" close={() => setRetracting(false)} busy={remove.isPending}>
      <p>Remove “{data.title}” from this timeline?</p>
      {remove.isError && <Failure error={remove.error} />}
      <div className="form-actions"><button className="secondary" disabled={remove.isPending} onClick={() => setRetracting(false)}>Cancel</button>
        <button className="danger" disabled={remove.isPending} onClick={() => remove.mutate()}>Retract</button></div>
    </Dialog>}
  </aside>;
}
