import { useRef, useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { api } from "@caseorg/api-client/http";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { Dialog, Failure, FormActions } from "./controls";
import { submit } from "./data";
import { relationshipsPath, relationshipUrl, type Relationship } from "./entityData";
import { CitationPicker, type PickedCitation } from "./EntitySources";
import { originalUrl } from "./evidenceData";
import { loadTimelineRecord } from "./timelineCsv";
import { timelineKey, timelinePath, timelineUrl, type TimelineDetail, type TimelineDraftOrigin } from "./timelineData";
import type { DatePrecision } from "./timelineDates";

type CsvRecord = Awaited<ReturnType<typeof loadTimelineRecord>>;
interface EditorProps { id: number; origin?: TimelineDraftOrigin; existing?: TimelineDetail; close: () => void }

function EventForm({ id, origin, existing, close, csv, relationship }: EditorProps & { csv?: CsvRecord; relationship?: Relationship }) {
  const navigate = useNavigate();
  const cache = useQueryClient();
  const [precision, setPrecision] = useState<DatePrecision>(existing?.precision || csv?.precision || "day");
  const [kept, setKept] = useState<PickedCitation[]>(() => (existing?.citations || relationship?.citations || []).map(c =>
    ({ id: c.anchor_id, original_id: c.original_id, description: `${c.filename} · v${c.version} · ${c.locator}` })));
  const [chosen, setChosen] = useState<PickedCitation | null>(null);
  const [picker, setPicker] = useState(0);
  const [message, setMessage] = useState("");
  const request = useRef<{ payload: string; id: string } | null>(null);
  const start = existing?.date_start || csv?.dateStart || "";
  const save = useMutation({
    mutationFn: (body: object) => submit<TimelineDetail>(timelinePath(id) + (existing ? "/" + existing.id : ""), existing ? "PATCH" : "POST", body),
    onSuccess: event => {
      void cache.invalidateQueries({ queryKey: ["investigations", id] });
      navigate(timelineUrl(id, event.id), { replace: true });
    },
  });
  function preserve(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    const ids = [...new Set([...kept.map(c => c.id), ...(chosen ? [chosen.id] : [])])];
    if (!ids.length && !csv) { setMessage("Select a saved citation for this event."); return; }
    const raw = String(form.get("start") || "");
    const dateStart = precision === "month" ? raw + "-01" : precision === "year" ? raw + "-01-01" : raw || null;
    const dateEnd = precision === "range" ? String(form.get("end")) : null;
    if (dateEnd && dateStart && dateEnd < dateStart) { setMessage("End date must be on or after start date."); return; }
    const body = { title: String(form.get("title")).trim(), note: String(form.get("note")).trim(), confidence: form.get("confidence"),
      precision, approximate: precision !== "unknown" && form.has("approximate"), date_start: dateStart, date_end: dateEnd,
      anchor_ids: ids, ...(csv && { dataset_id: origin?.dataset, row: origin?.row }),
      ...(!existing && relationship && { relationship_id: relationship.id }) };
    const payload = JSON.stringify(body);
    if (!request.current || request.current.payload !== payload) request.current = { payload, id: crypto.randomUUID() };
    setMessage("");
    save.mutate(existing ? body : { ...body, request_id: request.current.id });
  }
  function keepCitation() {
    if (!chosen) return;
    setKept(items => items.some(c => c.id === chosen.id) ? items : [...items, chosen]);
    setChosen(null); setPicker(n => n + 1);
  }
  return <Dialog title={existing ? "Edit event" : "New event"} busy={save.isPending} close={close}>
    <form onSubmit={preserve} onChange={() => { setMessage(""); save.reset(); }}>
      <fieldset className="plain-fields" disabled={save.isPending}>
        {relationship && <p className="metadata"><RefLink newTab to={relationshipUrl(id, relationship.id)}>
          {relationship.source.label} → {relationship.kind} → {relationship.target.label}</RefLink></p>}
        {csv && origin?.dataset && <div className="timeline-record-seed">
          <RefLink newTab to={originalUrl(id, origin.dataset) + "&row=" + origin.row}>{csv.filename} · {csv.locator}</RefLink>
          {csv.sourceDate && <p>Recorded date · {csv.sourceDate}</p>}
        </div>}
        <label>Event title<input name="title" autoFocus required maxLength={240} defaultValue={existing?.title ?? (csv?.title ??
          (relationship ? `${relationship.source.label} ${relationship.kind} ${relationship.target.label}` : "")).slice(0, 240)} /></label>
        <label>Date precision<select value={precision} onChange={e => setPrecision(e.target.value as DatePrecision)}>
          <option value="day">Day</option><option value="month">Month</option><option value="year">Year</option>
          <option value="range">Date range</option><option value="unknown">Unknown</option></select></label>
        <div key={precision}>
          {(precision === "day" || precision === "range") && <label>{precision === "day" ? "Event date" : "Start date"}
            <input type="date" name="start" required defaultValue={start} max="9999-12-31" /></label>}
          {precision === "month" && <label>Event month<input type="month" name="start" placeholder="YYYY-MM" pattern="[0-9]{4}-[0-9]{2}"
            required defaultValue={start.slice(0, 7)} max="9999-12" /></label>}
          {precision === "year" && <label>Event year<input name="start" inputMode="numeric" pattern="[0-9]{4}" maxLength={4} placeholder="YYYY"
            required defaultValue={start.slice(0, 4)} /></label>}
          {precision === "range" && <label>End date<input type="date" name="end" required defaultValue={existing?.date_end || ""} max="9999-12-31" /></label>}
        </div>
        {precision !== "unknown" && <label className="check-line"><input type="checkbox" name="approximate" defaultChecked={existing?.approximate} />Approximate date</label>}
        <label>Confidence<select name="confidence" defaultValue={existing?.confidence || relationship?.confidence || "unassessed"}>
          <option value="unassessed">Unassessed</option><option value="low">Low</option><option value="medium">Medium</option><option value="high">High</option></select></label>
        <label>Analyst note (optional)<textarea name="note" rows={2} maxLength={2000} defaultValue={existing?.note} /></label>
        <fieldset className="citation-fields"><legend>Original evidence</legend>
          {csv && <p>The mapped record cells will be cited when you save this event.</p>}
          {kept.map(c => <div className="applied-citation" key={c.id}>
            <RefLink newTab to={originalUrl(id, c.original_id, c.id)}>{c.description}</RefLink>
            <button type="button" className="quiet" onClick={() => setKept(list => list.filter(item => item.id !== c.id))}>Remove</button></div>)}
          <CitationPicker key={picker} id={id} initialOriginal={picker ? 0 : origin?.original} initialAnchor={picker ? 0 : origin?.anchor} onChange={setChosen} />
          <button type="button" className="secondary" disabled={!chosen} onClick={keepCitation}>Keep citation and add another</button>
        </fieldset>
      </fieldset>
      {message && <p className="failure" role="alert">{message}</p>}{save.isError && <Failure error={save.error} />}
      <FormActions action="Save event" close={close} busy={save.isPending} />
    </form>
  </Dialog>;
}

export function TimelineEditor(props: Omit<EditorProps, "existing"> & { existingId?: number }) {
  const { id, origin, close, existingId } = props;
  const dataset = origin?.dataset, row = origin?.row, relation = origin?.relationship;
  const existing = useQuery({ queryKey: [...timelineKey(id), "event", existingId],
    queryFn: ({ signal }) => api<TimelineDetail>(timelinePath(id) + "/" + existingId, { signal }), enabled: !!existingId });
  const csv = useQuery({ queryKey: ["investigations", id, "timeline-record", dataset, row],
    queryFn: ({ signal }) => loadTimelineRecord(id, dataset!, row!, signal), enabled: !!dataset && !!row });
  const relationship = useQuery({ queryKey: ["investigations", id, "relationships", relation],
    queryFn: ({ signal }) => api<Relationship>(relationshipsPath(id) + "/" + relation, { signal }), enabled: !!relation });
  const source = existingId ? existing : dataset ? csv : relation ? relationship : null;
  if (source && (!source.isSuccess || (!source.isFetchedAfterMount && source.isFetching))) return <Dialog title={existingId ? "Edit event" : "New event"} close={close} busy={false}>
    {source.isError ? <Failure error={source.error} retry={() => void source.refetch()} /> : <p role="status">Opening source…</p>}
  </Dialog>;
  return <EventForm id={id} close={close} origin={origin} csv={csv.data} relationship={relationship.data} existing={existing.data} />;
}
