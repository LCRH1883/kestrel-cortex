import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { api } from "@caseorg/api-client/http";
import { InvestigationAtlas } from "./InvestigationAtlas";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { Dialog, Empty, Failure } from "./controls";
import { investigationUrl, type Investigation } from "./data";
import { PageButtons } from "./PageButtons";
import { locationLabel, placeMapUrl, placesKey, placesPath, positionFrom, type PlaceList } from "./placeData";
import { PlaceEditor } from "./PlaceEditor";
import { PlaceInspector } from "./PlaceInspector";
import { AnalysisTabs } from "./SectionTabs";
import "./placeMap.css";

function positiveId(params: URLSearchParams, key: string) {
  const raw = params.get(key);
  if (raw && /^[1-9]\d*$/.test(raw) && Number.isSafeInteger(Number(raw))) return Number(raw);
}

function MapWorkspace({ id, data, selected }: { id: number; data: PlaceList; selected?: number }) {
  const navigate = useNavigate();
  const { places, page, total, page_size: size } = data;
  const selectedPlace = places.find(place => place.id === selected);
  const pins = places.flatMap(place => {
    if (place.precision === "unknown" || place.latitude === null || place.longitude === null) return [];
    return [{ id: place.id, label: place.title, latitude: place.latitude, longitude: place.longitude,
      radiusKm: place.radius_km ?? undefined, href: placeMapUrl(id, place.id, page) }];
  });
  const start = (page - 1) * size + 1;

  return <>
    <div className="place-toolbar">
      <p>{total > places.length && places.length > 0 ? `Showing ${start}–${start + places.length - 1} of ${total} places` :
        `${total} ${total === 1 ? "place" : "places"}`}
        {places.length > 0 && <span> · {pins.length} mapped · {places.length - pins.length} unresolved</span>}</p>
      <PageButtons page={page} total={total} size={size} label="Places" onChange={n => navigate(placeMapUrl(id, undefined, n))} />
    </div>
    <div className={selectedPlace ? "place-workspace has-selection" : "place-workspace"}>
      <div className="place-atlas">
        <InvestigationAtlas id={id} places={places} pins={pins} selectedId={selectedPlace?.id} />
        {places.length > 0 ? <ul className="place-list" aria-label="Places">{places.map(place =>
          <li key={place.id}><Link to={placeMapUrl(id, place.id, page)} aria-current={selected === place.id ? "true" : undefined}>
            <strong>{place.title}</strong>
            <span>{locationLabel(place)}</span>
            <span>{place.citation_count} {place.citation_count === 1 ? "citation" : "citations"}</span>
          </Link></li>)}</ul> :
          <Empty title={total ? "No places on this page" : "No places yet"}>
            {total ? <RefLink to={placeMapUrl(id)}>Show all places</RefLink> : "Add a place with a citation to its original evidence."}</Empty>}
      </div>
      {selectedPlace && <PlaceInspector key={selectedPlace.id} id={id} placeId={selectedPlace.id} page={page} />}
      {selected && !selectedPlace && <p role="status">Place unavailable on this page. <RefLink to={placeMapUrl(id, selected)}>Locate place</RefLink></p>}
    </div>
  </>;
}

export function PlaceMapPage({ investigation }: { investigation: Investigation }) {
  const id = investigation.id;
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const selected = positiveId(params, "place"), explicitPage = positiveId(params, "page");
  const page = explicitPage || (selected ? undefined : 1);
  const lookup = page ? undefined : selected;
  const list = useQuery({ queryKey: [...placesKey(id), "list", { page, lookup }],
    queryFn: ({ signal }) => api<PlaceList>(placesPath(id) + (lookup ? "?place_id=" + lookup : "?page=" + page), { signal }),
    refetchOnMount: "always", refetchOnWindowFocus: "always" });
  const origin = { original: positiveId(params, "original"), anchor: positiveId(params, "anchor"),
    entity: positiveId(params, "entity"), event: positiveId(params, "event") };
  const invalidOrigin = Object.entries(origin).some(([key, value]) => params.has(key) && !value) ||
    (!!origin.anchor && !origin.original) || [origin.original, origin.entity, origin.event].filter(Boolean).length > 1;
  const close = () => navigate(placeMapUrl(id, selected, explicitPage), { replace: true });

  return <section className="reading-width place-page" aria-label="Investigation map">
    <p className="parent-reference"><RefLink to={investigationUrl(id)}>{investigation.title}</RefLink></p>
    <header className="page-heading"><h1>Map</h1>
      <button className="primary" onClick={() => navigate(placeMapUrl(id, selected, explicitPage) + "&new=1")}>New place</button></header>
    <AnalysisTabs id={id} view="map" />
    {list.isError ? <><Failure error={list.error} retry={() => void list.refetch()} />
      {(selected || explicitPage) && <RefLink to={placeMapUrl(id)}>Show all places</RefLink>}</> :
      <>
        {list.isFetching && <p role="status">Opening map…</p>}
        <div hidden={list.isFetching || !list.data}>
          <MapWorkspace key={id} id={id} data={list.data && !list.isFetching ? list.data :
            { places: [], page: 1, page_size: 20, total: 0 }} selected={selected} />
        </div>
      </>}
    {params.has("new") && (invalidOrigin ? <Dialog title="New place" busy={false} close={close}>
      <p role="alert">This place link has an invalid source. Open a saved citation, place entity or timeline event to start again.</p>
    </Dialog> : <PlaceEditor key={id + "/" + params} id={id} origin={origin} position={positionFrom(params)} close={close} />)}
    {!params.has("new") && params.has("edit") && selected && <PlaceEditor key={id + "/" + selected} id={id} existingId={selected} close={close} />}
  </section>;
}
