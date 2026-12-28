import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { api } from "@caseorg/api-client/http";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { Dialog, Empty, Failure } from "./controls";
import { investigationUrl, type Investigation } from "./data";
import { PageButtons } from "./PageButtons";
import { AnalysisTabs } from "./SectionTabs";
import { eventDateLabel } from "./timelineDates";
import { newTimelineUrl, timelineKey, timelinePath, timelineUrl, type TimelineList } from "./timelineData";
import { TimelineEditor } from "./TimelineEditor";
import { TimelineInspector } from "./TimelineInspector";
import "./timeline.css";

function EventList({ id, data, selected }: { id: number; data: TimelineList; selected?: number }) {
  return <ol className="timeline-events" aria-label="Timeline events">{data.events.map((event, index) => {
    const year = event.date_start?.slice(0, 4);
    const firstInGroup = index === 0 || year !== data.events[index - 1].date_start?.slice(0, 4);
    return <li key={event.id}>
      {firstInGroup && <h2 className="timeline-year">{year || "Undated"}</h2>}
      <Link className="timeline-event" to={timelineUrl(id, event.id, data.page)} aria-current={event.id === selected ? "true" : undefined}>
        <span className="timeline-date">{eventDateLabel(event)}</span><strong>{event.title}</strong>
        <span className="timeline-row-meta">Confidence · {event.confidence} · {event.citation_count} {event.citation_count === 1 ? "citation" : "citations"}</span>
      </Link></li>;
  })}</ol>;
}

export function TimelinePage({ investigation }: { investigation: Investigation }) {
  const id = investigation.id;
  const [params] = useSearchParams();
  const navigate = useNavigate();
  function number(name: string) {
    const raw = params.get(name);
    const n = Number(raw);
    return raw && /^[1-9]\d*$/.test(raw) && Number.isSafeInteger(n) ? n : undefined;
  }
  const selected = number("event"), explicitPage = number("page");
  const page = explicitPage || (selected ? undefined : 1);
  const lookup = page ? undefined : selected;
  const list = useQuery({ queryKey: [...timelineKey(id), "list", { page, lookup }],
    queryFn: ({ signal }) => api<TimelineList>(timelinePath(id) + (lookup ? "?event_id=" + lookup : "?page=" + page), { signal }),
    refetchOnMount: "always", refetchOnWindowFocus: "always" });
  const data = list.isSuccess && !list.isFetching ? list.data : undefined;
  const visible = selected !== undefined && data?.events.some(event => event.id === selected);
  const origin = { original: number("original"), anchor: number("anchor"), relationship: number("relationship"), dataset: number("dataset"), row: number("row") };
  const invalidOrigin = Object.entries(origin).some(([key, value]) => params.has(key) && !value)
    || (!!origin.dataset !== !!origin.row) || (origin.row !== undefined && origin.row < 2)
    || (!!origin.anchor && !origin.original) || (!!origin.dataset && !!origin.relationship);
  const closeNew = () => navigate(timelineUrl(id), { replace: true });
  return <section className="reading-width timeline-page" aria-label="Investigation timeline">
    <p className="parent-reference"><RefLink to={investigationUrl(id)}>{investigation.title}</RefLink></p>
    <header className="page-heading"><h1>Timeline</h1>
      <button className="primary" onClick={() => navigate(newTimelineUrl(id))}>New event</button></header>
    <AnalysisTabs id={id} view="timeline" />
    {list.isError ? <><Failure error={list.error} retry={() => void list.refetch()} />
      {selected && <RefLink to={timelineUrl(id)}>Show all events</RefLink>}</> :
      !data ? <p role="status">Opening timeline…</p> :
        !data.events.length ? <Empty title="No timeline events">Add an event with a citation to a preserved original.</Empty> :
          <><div className="timeline-toolbar"><p>{data.total > data.events.length
            ? `Events ${(data.page - 1) * data.page_size + 1}–${(data.page - 1) * data.page_size + data.events.length} of ${data.total}`
            : `${data.total} ${data.total === 1 ? "event" : "events"}`}</p>
            <PageButtons page={data.page} size={data.page_size} total={data.total}
              onChange={n => navigate(timelineUrl(id, undefined, n))} /></div>
            <div className={visible ? "timeline-workspace has-selection" : "timeline-workspace"}>
              <EventList id={id} data={data} selected={selected} />
              {visible && <TimelineInspector key={selected} id={id} eventId={selected} page={data.page} />}
              {!!selected && !visible && <p role="status">Event unavailable on this page. <RefLink to={timelineUrl(id, selected)}>Locate event</RefLink></p>}
            </div></>}
    {params.has("new") && (invalidOrigin ? <Dialog title="New event" busy={false} close={closeNew}>
      <p role="alert">This event link has an invalid source. Open a saved citation, dataset record or relationship to start again.</p>
    </Dialog> : <TimelineEditor key={params.toString()} origin={origin} id={id} close={closeNew} />)}
    {!params.has("new") && params.has("edit") && selected && <TimelineEditor key={selected} existingId={selected} id={id}
      close={() => navigate(timelineUrl(id, selected, page), { replace: true })} />}
  </section>;
}
