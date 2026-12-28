import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { api, ApiError } from "@caseorg/api-client/http";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { CitedOriginals } from "./CitedOriginals";
import { Dialog, Failure } from "./controls";
import { entityUrl } from "./entityData";
import { locationLabel, placeMapUrl, placesKey, placesPath, type PlaceDetail } from "./placeData";
import { timelineUrl } from "./timelineData";
import { eventDateLabel } from "./timelineDates";

export function PlaceInspector({ id, placeId, page }: { id: number; placeId: number; page: number }) {
  const navigate = useNavigate();
  const cache = useQueryClient();
  const [retracting, setRetracting] = useState(false);
  const heading = useRef<HTMLHeadingElement>(null);
  const revealed = useRef(false);
  const path = placesPath(id) + "/" + placeId;
  const place = useQuery({ queryKey: [...placesKey(id), "detail", placeId],
    queryFn: ({ signal }) => api<PlaceDetail>(path, { signal }), refetchOnMount: "always", refetchOnWindowFocus: "always" });
  const retract = useMutation({ mutationFn: () => api<void>(path, { method: "DELETE" }), onSuccess: () => {
    navigate(placeMapUrl(id, undefined, page), { replace: true });
    void cache.invalidateQueries({ queryKey: ["investigations", id] });
  } });

  const data = place.isSuccess && !place.isFetching ? place.data : undefined;
  useEffect(() => {
    if (place.error instanceof ApiError && [404, 409].includes(place.error.status)) {
      void cache.invalidateQueries({ queryKey: [...placesKey(id), "list"] });
    }
  }, [cache, id, place.error]);
  useLayoutEffect(() => {
    if (revealed.current || place.isPending || place.isFetching || document.querySelector("dialog[open]")) return;
    revealed.current = true;
    heading.current?.focus({ preventScroll: true });
    if (window.matchMedia("(max-width: 980px)").matches) heading.current?.scrollIntoView({ block: "start" });
  }, [place.isFetching, place.isPending]);

  return <aside className="place-evidence" aria-label="Place evidence">
    <header><h2 ref={heading} tabIndex={-1}>{data?.title || "Place evidence"}</h2>
      <RefLink to={placeMapUrl(id, undefined, page)}>Close evidence</RefLink></header>
    {place.isError ? <Failure error={place.error} retry={() => void place.refetch()} /> :
      !data ? <p role="status">Checking original evidence…</p> : <>
        <p className="place-position">{locationLabel(data)}</p>
        <p className="metadata">Confidence · {data.confidence}</p>
        {data.note && <p className="preserve">{data.note}</p>}
        {data.entity && <p>Place entity · <RefLink to={entityUrl(id, data.entity.id)}>{data.entity.label}</RefLink></p>}
        {data.event && <p>Timeline event · <RefLink to={timelineUrl(id, data.event.id)}>{data.event.title}</RefLink>
          {" · "}{eventDateLabel(data.event)}</p>}
        <CitedOriginals id={id} citations={data.citations} />
        <div className="compact-actions"><button className="secondary"
          onClick={() => navigate(placeMapUrl(id, placeId, page) + "&edit=1")}>Edit place</button>
          <button className="quiet" onClick={() => setRetracting(true)}>Retract place</button></div>
      </>}
    {data && retracting && <Dialog title="Retract place?" close={() => setRetracting(false)} busy={retract.isPending}>
      <p>Remove “{data.title}” from this investigation map?</p>
      {retract.isError && <Failure error={retract.error} />}
      <div className="form-actions"><button className="secondary" disabled={retract.isPending} onClick={() => setRetracting(false)}>Cancel</button>
        <button className="danger" disabled={retract.isPending} onClick={() => retract.mutate()}>Retract</button></div>
    </Dialog>}
  </aside>;
}
