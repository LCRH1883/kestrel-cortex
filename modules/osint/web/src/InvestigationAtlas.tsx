import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { PlaceMap } from "@caseorg/ui/geo/PlaceMap";
import type { Coordinate, MapPlace } from "@caseorg/ui/geo/geography";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { Failure } from "./controls";
import { originalUrl } from "./evidenceData";
import { drawing, lengthLabel, type Feature } from "./mapLayers";
import { useSpatial } from "./SpatialAnalysis";
import { MapOverlay } from "./MapOverlay";
import { useMapLayers } from "./useMapLayers";
import { newPlaceUrl, type Place } from "./placeData";
import "./atlas.css";

type Mode = "Explore" | "Measure" | "Draw area" | "Drop pin" | "Nearby" | "Sequence";
const modes: Mode[] = ["Explore", "Measure", "Draw area", "Drop pin", "Nearby", "Sequence"];
const filters = ["All evidence", "Exact points", "Approximate areas", "Linked events", "Linked entities", "Hide evidence"];
function matches(place: Place, filter: string) {
  switch (filter) {
    case "Exact points": return place.precision === "point";
    case "Approximate areas": return place.precision === "area";
    case "Linked events": return !!place.event_id;
    case "Linked entities": return !!place.entity_id;
    default: return true;
  }
}

export function InvestigationAtlas({ id, pins, places, selectedId }: {
  id: number; pins: MapPlace[]; places: Place[]; selectedId?: number;
}) {
  const { list, files, layers, save, show, hide, target, setTarget, full } = useMapLayers(id);
  const [mode, setMode] = useState<Mode>("Explore");
  const [filter, setFilter] = useState(filters[0]);
  const [search, setSearch] = useState("");
  const [focus, setFocus] = useState<Coordinate[]>();
  const [points, setPoints] = useState<Coordinate[]>([]);
  const navigate = useNavigate();
  const uploadRequest = useRef<string | null>(null);
  const drawingRequest = useRef<{ body: string; request: string } | null>(null);
  const [label, setLabel] = useState("");
  const [open, setOpen] = useState(false);
  const targetLayer = layers.find(layer => layer.file.id === target);
  useEffect(() => {
    if (targetLayer?.features.length) {
      setFocus(targetLayer.features.flatMap(f => f.paths.flat()));
      setTarget(undefined);
    }
  }, [targetLayer, setTarget]);

  const spatial = useSpatial(id, mode, points);
  const features = [...spatial.features, ...layers.flatMap(l => l.features)];
  const visible = pins.filter(p => places.some(place => place.id === p.id && matches(place, filter)));
  const hidden = filter === "Hide evidence";
  const term = search.trim().toLowerCase();
  const results = !term ? [] : [
    ...(hidden ? [] : visible.filter(p => p.label.toLowerCase().includes(term)).map(p => ({ name: p.label, points: [p], source: "Place" }))),
    ...layers.flatMap(l => l.features.filter(f => f.name.toLowerCase().includes(term)).slice(0, 8)
      .map(f => ({ name: f.name, points: f.paths.flat(), source: l.file.title }))),
  ].slice(0, 8);

  const area = mode === "Draw area";
  const drawingMode = area || mode === "Measure";
  const ready = points.length >= (area ? 3 : 2);
  const draft: Feature | undefined = points.length ? {
    kind: area ? "area" : "measurement", paths: [points], closed: area && ready, name: "",
  } : undefined;
  const picking = mode !== "Explore" && mode !== "Sequence";
  function pick(p: Coordinate) {
    const point = { latitude: +p.latitude.toFixed(6), longitude: +p.longitude.toFixed(6) };
    if (mode === "Nearby") setPoints([point]);
    else if (mode === "Drop pin") {
      setMode("Explore");
      navigate(newPlaceUrl(id, {}, { ...point, note: "Location selected manually on the map." }));
    } else if (!save.isPending) setPoints(old => {
      const check = area ? old : old.slice(-1);
      return check.some(q => q.latitude === point.latitude && q.longitude === point.longitude) ? old : [...old, point];
    });
  }
  function clear() {
    setPoints([]);
    setLabel("");
    drawingRequest.current = null;
  }

  return <div className="atlas">
    <div className="atlas-row">
      <div className="atlas-search" onBlur={event => {
          if (!event.currentTarget.contains(event.relatedTarget)) setSearch("");
        }}>
        <input type="search" aria-label="Search visible places and map layers" placeholder="Find a place or street" value={search}
          onChange={event => setSearch(event.target.value)} onKeyDown={event => { if (event.key === "Escape") setSearch(""); }} />
        {term && <div className="atlas-results">
          {!results.length && <p role="status">No matches in visible layers or places on this page.</p>}
          {results.map((r, i) => <button key={i} onMouseDown={event => event.preventDefault()} onClick={() => { setFocus([...r.points]); setSearch(""); }}>
            {r.name} <small> · {r.source}</small></button>)}
        </div>}
      </div>
      <select aria-label="Evidence overlay" value={filter} onChange={e => setFilter(e.target.value)}>
        {filters.map(f => <option key={f}>{f}</option>)}
      </select>
      <button aria-expanded={open} onClick={() => setOpen(!open)}>Offline layers · {layers.length}</button>
    </div>
    {open && <section className="atlas-files" aria-label="Offline layers">
      <p>Import a local region into Evidence. Choose GeoJSON or OpenStreetMap XML (.osm), up to 8 MiB. Open up to three layers.</p>
      <form className="atlas-row" onSubmit={event => {
        event.preventDefault();
        const file = new FormData(event.currentTarget).get("region");
        if (file instanceof File) {
          const form = event.currentTarget;
          uploadRequest.current ??= crypto.randomUUID();
          save.mutate({ file, request: uploadRequest.current }, {
            onSuccess: () => { uploadRequest.current = null; form.reset(); },
          });
        }
      }}>
        <input aria-label="Region file" type="file" name="region" onChange={() => { uploadRequest.current = null; save.reset(); }} required accept=".geojson,.osm" disabled={full || save.isPending} />
        <button disabled={full || save.isPending}>Import region</button>
      </form>
      {list.isFetching && <p role="status">Checking access…</p>}
      {files.map(f => {
        const layer = layers.find(l => l.file.id === f.id);
        return <div className="atlas-row" key={f.id}>
          <label><input type="checkbox" checked={!!layer} disabled={save.isPending || (!layer && full)}
            onChange={e => e.target.checked ? show(f.id) : hide(f.id)} /> {f.title}</label>
          {layer && <button disabled={!layer.features.length} onClick={() => show(f.id)}>Zoom to layer</button>}
          <RefLink to={originalUrl(id, f.id)}>Open original</RefLink>
        </div>;
      })}
    </section>}
    {list.isError && <Failure error={list.error} retry={() => void list.refetch()} />}
    {layers.map(({ file, query, features }) => <div className="atlas-key" key={file.id}>
      {query.isError ? <Failure error={query.error} retry={() => void query.refetch()} /> :
        <span>{file.title} · {query.isFetching ? "Opening…" : features.length + " features"}
          {features.length === 1 && ["area", "measurement"].includes(features[0].kind) &&
            " · " + (features[0].closed ? "Outer perimeter " : "") + lengthLabel(features[0].paths[0])}</span>}
    </div>)}
    {layers.some(l => /\.osm$/i.test(l.file.filename)) && <p className="atlas-key">© OpenStreetMap contributors · openstreetmap.org/copyright · ODbL</p>}
    {layers.some(l => l.features.length) && <div className="atlas-key atlas-legend">
      <span>Streets</span><span>Parks</span><span>Water</span><span>Areas and measurements</span>
    </div>}
    <div className="atlas-row" role="group" aria-label="Map tools">{modes.map(m =>
      <button key={m} aria-pressed={m === mode} disabled={save.isPending || (drawingMode && !!points.length && m !== mode)}
        onClick={() => { if (mode !== m) clear(); setMode(m); }}>{m}</button>)}
      {drawingMode && <>
        <button disabled={!points.length || save.isPending} onClick={() => setPoints(points.slice(0, -1))}>Undo</button>
        <button disabled={!points.length || save.isPending} onClick={clear}>Clear</button>
        <output>{points.length} points · {area && ready && "Perimeter "}{lengthLabel(points, area)}</output>
      </>}
    </div>
    {spatial.controls}
    {spatial.selected.length > 0 && <div className="atlas-row">
      <button onClick={() => setFocus([...spatial.selected])}>Fit {spatial.selected.length} matches</button>
    </div>}
    {ready && <form className="atlas-row" onSubmit={event => {
      event.preventDefault();
      const body = drawing(label.trim(), points, area);
      if (drawingRequest.current?.body !== body) drawingRequest.current = { body, request: crypto.randomUUID() };
      const file = new File([body], area ? "area.geojson" : "distance.geojson", { type: "application/geo+json" });
      save.mutate({ file, label: label.trim(), request: drawingRequest.current.request }, {
        onSuccess: () => { clear(); setMode("Explore"); },
      });
    }}>
      <input aria-label="Drawing name" placeholder="Name this drawing" required maxLength={120} value={label}
        disabled={save.isPending} onChange={e => setLabel(e.target.value)} />
      <button disabled={save.isPending || full || !label.trim()}>Save drawing</button>
      <small>{full ? "Hide a layer before saving." : "Saved in Evidence as an analyst drawing."}</small>
    </form>}
    {save.isPending && <p role="status">Saving layer…</p>}
    {save.isError && <Failure error={save.error} />}
    <PlaceMap places={visible} selectedId={selectedId} focus={focus} hidePins={hidden}
      onPick={picking ? pick : undefined}
      overlay={(camera, size) => <MapOverlay camera={camera} size={size} features={features} draft={draft} picking={picking} />} />
    {spatial.results}
  </div>;
}
