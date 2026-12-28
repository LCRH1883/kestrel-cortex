import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@caseorg/api-client/http";
import type { Coordinate } from "@caseorg/ui/geo/geography";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { Failure } from "./controls";
import { distanceKm, insideArea, lengthLabel, type Feature } from "./mapLayers";
import { placeMapUrl, placesKey, placesPath, type PlaceDetail } from "./placeData";
import { timelineUrl } from "./timelineData";
import { eventDateLabel } from "./timelineDates";

type Observation = Coordinate & Pick<PlaceDetail, "id" | "title" | "event" | "radius_km">;

export function useSpatial(id: number, mode: string, points: Coordinate[]) {
  const [radius, setRadius] = useState("5");
  const [term, setTerm] = useState("");
  const [from, setFrom] = useState("");
  const [until, setUntil] = useState("");
  const sequence = mode === "Sequence", nearby = mode === "Nearby";
  const area = mode === "Draw area" && points.length >= 3;
  const enabled = sequence || area || (nearby && !!points.length);
  const query = useQuery({
    queryKey: [...placesKey(id), "spatial"], enabled, gcTime: 0, refetchOnWindowFocus: "always", retry: false,
    queryFn: ({ signal }) => api<{ places: Observation[] }>(placesPath(id) + "/spatial", { signal }),
  });
  const checked = enabled && query.isSuccess && !query.isFetching;
  const rows = checked ? query.data.places : [];
  const selected = rows.filter(p => {
    if (nearby) return Number(radius) > 0 && distanceKm([points[0], p]) <= Number(radius);
    if (area) return insideArea(p, points);
    if (!p.event?.date_start || (from && until && from > until)) return false;
    const { date_start: start, date_end: end, title } = p.event;
    return (!from || (end ?? start) >= from) && (!until || start <= until) &&
      (title + " " + p.title).toLowerCase().includes(term.trim().toLowerCase());
  });
  if (nearby) selected.sort((a, b) => distanceKm([points[0], a]) - distanceKm([points[0], b]));
  if (sequence) selected.sort((a, b) => a.event!.date_start!.localeCompare(b.event!.date_start!) || a.id - b.id);
  const features: Feature[] = selected.map((p, i) => ({
    paths: [[p]], closed: false, kind: "landmark", name: (sequence ? (i + 1) + ". " : "") + p.title,
  }));
  if (sequence && selected.length > 1)
    features.push({ kind: "measurement", closed: false, paths: [selected], name: "" });

  const controls = nearby ? <div className="atlas-row">
    <label>Radius (km) <input type="number" min="0.001" step="any" value={radius} onChange={e => setRadius(e.target.value)} /></label>
    Select a centre on the map.
  </div> : sequence ? <div className="atlas-row">
    <input type="search" aria-label="Filter event or place" placeholder="Event or place" value={term} onChange={e => setTerm(e.target.value)} />
    <label>From <input type="date" value={from} onChange={e => setFrom(e.target.value)} /></label>
    <label>Through <input type="date" value={until} onChange={e => setUntil(e.target.value)} /></label>
    {from && until && from > until && <span role="alert">Check the date range.</span>}
  </div> : null;
  const results = enabled && <section className="atlas-files" aria-label="Spatial results">
    {query.isFetching && <p role="status">Verifying mapped evidence…</p>}
    {query.isError && <Failure error={query.error} retry={() => void query.refetch()} />}
    {checked && <>
      <strong>{selected.length} of {rows.length} mapped places · {sequence ? "Dated events" : nearby ? "Nearby" : "Inside area"}</strong>
      <p>{sequence ? "Lines connect observations by event start date. They do not establish a route or a common subject."
        : "Includes all pages. Approximate locations are compared by their centres."}</p>
      <ol className="atlas-observations">{selected.map((place, index) => <li key={place.id}>
        <RefLink to={placeMapUrl(id, place.id)}>{place.title}</RefLink>
        {place.radius_km && <span> · ±{place.radius_km} km</span>}
        {nearby && <span> · {lengthLabel([points[0], place])}</span>}
        {place.event && <> · <RefLink to={timelineUrl(id, place.event.id)}>{place.event.title}</RefLink>
          {" · " + eventDateLabel(place.event)}</>}
        {sequence && index > 0 && <span> · {lengthLabel([selected[index - 1], place])} from previous</span>}
      </li>)}</ol>
    </>}
  </section>;
  return { features, controls, results, selected };
}
