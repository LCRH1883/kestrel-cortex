import { useEffect, useRef, useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { api, ApiError } from "@caseorg/api-client/http";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { Dialog, Failure, FormActions } from "./controls";
import { submit } from "./data";
import { entitiesPath, entityUrl, type EntityDetail, type LinkCitation, type SourceCitation } from "./entityData";
import { CitationPicker, type PickedCitation } from "./EntitySources";
import { originalUrl } from "./evidenceData";
import { placeMapUrl, placesKey, placesPath, type PlaceDetail, type PlaceOrigin, type PlacePosition, type PlacePrecision } from "./placeData";
import type { Confidence } from "./reportData";
import { timelinePath, timelineUrl, type TimelineDetail } from "./timelineData";

interface DraftSource {
  title: string; citations: (SourceCitation | LinkCitation)[]; confidence?: Confidence;
  link?: string; existing?: PlaceDetail;
}

async function loadSource(id: number, origin: PlaceOrigin, existingId: number | undefined, signal: AbortSignal): Promise<DraftSource> {
  if (existingId) {
    const place = await api<PlaceDetail>(placesPath(id) + "/" + existingId, { signal });
    return { title: place.title, confidence: place.confidence, citations: place.citations, existing: place };
  }
  if (origin.entity) {
    const { entity } = await api<EntityDetail>(entitiesPath(id) + "/" + origin.entity, { signal });
    if (entity.kind !== "place") throw new Error("Choose an entity recorded as a place.");
    return { title: entity.label, citations: entity.citations, link: entityUrl(id, entity.id) };
  }
  const event = await api<TimelineDetail>(timelinePath(id) + "/" + origin.event, { signal });
  return { title: event.title, citations: event.citations, confidence: event.confidence, link: timelineUrl(id, event.id) };
}

interface EditorProps { id: number; existingId?: number; origin?: PlaceOrigin; position?: PlacePosition; close: () => void }

function PlaceForm({ id, origin, position, close, source, checking, sourceError, retry }: EditorProps & {
  source?: DraftSource; checking: boolean; sourceError: Error | null; retry: () => void;
}) {
  const navigate = useNavigate();
  const cache = useQueryClient();
  const place = source?.existing;
  const [precision, setPrecision] = useState<PlacePrecision>(place?.precision ?? "point");
  const [kept, setKept] = useState<PickedCitation[]>(() => (source?.citations ?? []).map(c => ({
    id: "anchor_id" in c ? c.anchor_id : c.id, original_id: c.original_id, description: `${c.filename} · v${c.version} · ${c.locator}`,
  })));
  const [chosen, setChosen] = useState<PickedCitation | null>(null);
  const [picker, setPicker] = useState(0);
  const [message, setMessage] = useState("");
  const request = useRef<{ fingerprint: string; id: string } | null>(null);
  const save = useMutation({
    mutationFn: (values: object) => submit<PlaceDetail>(placesPath(id) + (place ? "/" + place.id : ""), place ? "PATCH" : "POST", values),
    onSuccess: saved => {
      void cache.invalidateQueries({ queryKey: ["investigations", id] });
      navigate(placeMapUrl(id, saved.id), { replace: true });
    },
  });

  function preserve(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (checking || sourceError || save.isPending) return;
    const fields = new FormData(e.currentTarget);
    const title = String(fields.get("title") ?? "").trim();
    if (!title) { setMessage("Enter a place name."); return; }
    const anchorIds = [...new Set([...kept.map(c => c.id), ...(chosen ? [chosen.id] : [])])];
    if (!anchorIds.length || anchorIds.length > 12) { setMessage("Choose between one and twelve saved citations."); return; }
    function number(name: string) {
      const raw = fields.get(name);
      return typeof raw === "string" && raw.trim() ? Number(raw) : null;
    }
    const latitude = precision === "unknown" ? null : number("latitude");
    const longitude = precision === "unknown" ? null : number("longitude");
    const radius = precision === "area" ? number("radius") : null;
    if (precision !== "unknown" && (latitude === null || !Number.isFinite(latitude) || Math.abs(latitude) > 90 ||
      longitude === null || !Number.isFinite(longitude) || Math.abs(longitude) > 180)) {
      setMessage("Enter a latitude from −90 to 90 and a longitude from −180 to 180."); return;
    }
    if (precision === "area" && (radius === null || !Number.isFinite(radius) || radius <= 0 || radius > 20000)) {
      setMessage("Enter a radius greater than zero and at most 20,000 km."); return;
    }
    const body = { title, note: String(fields.get("note") ?? "").trim(), precision, latitude, longitude, radius_km: radius,
      confidence: fields.get("confidence"), anchor_ids: anchorIds, ...(origin?.entity && { entity_id: origin.entity }),
      ...(origin?.event && { event_id: origin.event }) };
    const fingerprint = JSON.stringify(body);
    if (!request.current || request.current.fingerprint !== fingerprint) request.current = { fingerprint, id: crypto.randomUUID() };
    setMessage("");
    save.mutate(place ? body : { ...body, request_id: request.current.id });
  }

  function keepCitation() {
    if (!chosen) return;
    setKept(items => items.some(c => c.id === chosen.id) ? items : [...items, chosen]);
    setChosen(null);
    setPicker(n => n + 1);
  }

  return <Dialog title={place ? "Edit place" : "New place"} busy={save.isPending} close={close}>
    {sourceError ? <Failure error={sourceError} retry={retry} /> : checking && <p role="status">Checking original evidence…</p>}
    <form className="place-form" hidden={checking || !!sourceError} onSubmit={preserve} onChange={() => { setMessage(""); save.reset(); }}>
      <fieldset className="plain-fields" disabled={save.isPending || checking || !!sourceError}>
        {source?.link && <p className="metadata"><RefLink newTab to={source.link}>{source.title}</RefLink></p>}
        <label>Place name<input autoFocus name="title" required maxLength={240} defaultValue={source?.title.slice(0, 240)} /></label>
        <label>Location precision<select value={precision} onChange={e => setPrecision(e.target.value as PlacePrecision)}>
          <option value="point">Point</option><option value="area">Approximate area</option><option value="unknown">Unresolved location</option>
        </select></label>
        <div className="place-coordinates" hidden={precision === "unknown"}>
          <label>Latitude<input name="latitude" type="number" step="any" disabled={precision === "unknown"} required={precision !== "unknown"} min="-90" max="90"
            defaultValue={place?.latitude ?? position?.latitude ?? ""} /></label>
          <label>Longitude<input name="longitude" type="number" step="any" disabled={precision === "unknown"} required={precision !== "unknown"} min="-180" max="180"
            defaultValue={place?.longitude ?? position?.longitude ?? ""} /></label>
        </div>
        <label hidden={precision !== "area"}>Radius (km)<input name="radius" type="number" step="any" min="0" max="20000"
          disabled={precision !== "area"} required={precision === "area"} defaultValue={place?.radius_km ?? ""} /></label>
        <label>Confidence<select name="confidence" defaultValue={source?.confidence ?? "unassessed"}>
          <option value="unassessed">Unassessed</option><option value="low">Low</option><option value="medium">Medium</option><option value="high">High</option>
        </select></label>
        <label>Analyst note (optional)<textarea name="note" rows={2} maxLength={2000} defaultValue={place?.note ?? position?.note} /></label>
        <fieldset className="citation-fields"><legend>Original evidence</legend>
          {kept.map(c => <div className="applied-citation" key={c.id}>
            <RefLink newTab to={originalUrl(id, c.original_id, c.id)}>{c.description}</RefLink>
            <button type="button" className="quiet" onClick={() => setKept(items => items.filter(item => item.id !== c.id))}>Remove</button>
          </div>)}
          <CitationPicker key={picker} id={id} initialOriginal={picker ? 0 : origin?.original}
            initialAnchor={picker ? 0 : origin?.anchor} onChange={setChosen} />
          <button type="button" className="secondary" disabled={!chosen} onClick={keepCitation}>Keep citation and add another</button>
        </fieldset>
      </fieldset>
      {message && <p className="failure" role="alert">{message}</p>}
      {save.isError && <Failure error={save.error} />}
      <FormActions action="Save place" busy={save.isPending} close={close} />
    </form>
  </Dialog>;
}

export function PlaceEditor({ id, existingId, origin = {}, position, close }: EditorProps) {
  const needsSource = !!(existingId || origin.entity || origin.event);
  const source = useQuery({ queryKey: [...placesKey(id), "editor", existingId, origin.entity, origin.event],
    queryFn: ({ signal }) => loadSource(id, origin, existingId, signal), enabled: needsSource,
    refetchOnMount: "always", refetchOnWindowFocus: "always" });

  const denied = source.error instanceof ApiError && [401, 403, 404, 409].includes(source.error.status);
  const [verifiedHere, setVerifiedHere] = useState(false);
  useEffect(() => {
    if (denied) setVerifiedHere(false);
    else if (source.isSuccess && source.isFetchedAfterMount) setVerifiedHere(true);
  }, [denied, source.isSuccess, source.isFetchedAfterMount]);
  if (needsSource && (!source.data || !verifiedHere || denied)) return <Dialog title={existingId ? "Edit place" : "New place"} busy={false} close={close}>
    {source.isError ? <Failure error={source.error} retry={() => void source.refetch()} /> : <p role="status">Opening source…</p>}
  </Dialog>;
  return <PlaceForm id={id} origin={origin} position={position} source={source.data} checking={source.isFetching} sourceError={source.error}
    retry={() => void source.refetch()} close={close} />;
}
