import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import { api } from "@caseorg/api-client/http";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { RightOutlined } from "@caseorg/ui/icons";
import { Dialog, Empty, Failure, FormActions } from "./controls";
import { displayDate, submit } from "./data";
import { originalUrl } from "./evidenceData";
import { FlagRow } from "./EvidenceFlags";
import { entityUrl } from "./entityData";
import { PageButtons } from "./PageButtons";
import { placeMapUrl } from "./placeData";
import { RepeatedCitations } from "./RepeatedCitations";
import { analysisUrl, citationLabel } from "./reportData";
import { localDay, queues, reviewKey, reviewPath, type FindingItem, type Queue, type QueuePage } from "./reviewData";
import { reliabilityLabels } from "./sourceReviewData";
import { timelineUrl } from "./timelineData";

function FindingDecision({ id, item, close }: { id: number; item: FindingItem; close: () => void }) {
  const cache = useQueryClient();
  const finding = item.finding;
  const [schedule, setSchedule] = useState("");
  const save = useMutation({
    mutationFn: (fields: object) => submit(reviewPath(id) + "/findings/" + finding.id, "POST", fields),
    onSuccess: () => {
      close();
      void cache.invalidateQueries({ queryKey: reviewKey(id) });
    },
  });
  function store(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    save.mutate({ token: item.token, note: new FormData(event.currentTarget).get("note"), next_on: schedule || null });
  }
  return <Dialog title="Review finding" busy={save.isPending} close={close}>
    <h3 className="preserve">{finding.title}</h3>
    <p className="preserve">{finding.body}</p>
    <p className="muted">Confidence · {finding.confidence}</p>
    {finding.rationale && <p className="preserve">{finding.rationale}</p>}
    <ul className="citation-list">{finding.citations.map(ref => <li key={ref.anchor_id}>
      <span className="role-word">{citationLabel(ref)}</span> <RefLink to={originalUrl(id, ref.original_id, ref.anchor_id)}>
        {ref.filename} · {ref.locator}</RefLink>
      <span className="match-reasons">Reliability · {reliabilityLabels[ref.reliability]}</span>
    </li>)}</ul>
    <RepeatedCitations id={id} repeats={finding.repeats} files={finding.citations} />
    <RefLink to={analysisUrl(id, "findings") + "&edit=" + finding.id}>Edit finding</RefLink>
    <form className="review-form" onSubmit={store}>
      <label>Private review note<textarea name="note" rows={3} defaultValue={item.note} maxLength={1200} /></label>
      <label>Review again on<input type="date" value={schedule} min={localDay()} onChange={e => setSchedule(e.target.value)} /></label>
      <p className="field-hint">Leave blank to finish this review. Your note and reminder stay out of reports.</p>
      {save.isError && <Failure error={save.error} />}
      <FormActions close={close} busy={save.isPending} action={schedule ? "Schedule next review" : "Mark reviewed"} />
    </form>
  </Dialog>;
}

const descriptions: Record<Queue, string> = {
  pending: "New, changed and due findings. Review the evidence and set a reminder if needed.",
  scheduled: "Findings with an upcoming review date or a private reminder.",
  reviewed: "A change to a finding or its assessed citations returns it to the review queue.",
  flags: "Originals and citations you flagged. Open a title to return to its source.",
  completed: "Completed evidence reviews. You can reopen any flag.",
  entities: "Compare the cited observations before joining identities. More suggestions can appear after a decision.",
  sources: "Open an original and edit its reliability assessment.",
  places: "Open an observation on the map to check its evidence and set its location.",
  events: "Open an event on the timeline to check its evidence and set its date.",
};

export function ReviewQueues({ id }: { id: number }) {
  const [params, setParams] = useSearchParams();
  const [opened, setOpened] = useState<FindingItem>();
  const raw = params.get("queue") || "";
  const kind: Queue = Object.hasOwn(queues, raw) ? raw as Queue : "pending";
  const today = localDay();
  const query = new URLSearchParams({ queue: kind, page: params.get("page") || "1", today }).toString();
  const page = useQuery({
    queryKey: [...reviewKey(id), "queues", query], gcTime: 0,
    queryFn: ({ signal }) => api<QueuePage>(`${reviewPath(id)}/queues?${query}`, { signal }),
  });
  function choose(queue: Queue, number = 1) {
    setOpened(undefined);
    setParams({ view: "queues", queue, ...(number > 1 ? { page: String(number) } : {}) });
  }
  return <div className="review-queues">
    <nav aria-label="Review queues">
      {(Object.keys(queues) as Queue[]).map(key =>
        <button type="button" key={key} aria-pressed={key === kind} onClick={() => choose(key)}>
          {queues[key]} <span>{page.data?.counts[key].toLocaleString()}</span></button>)}
    </nav>
    <section aria-label={queues[kind]}>
      <h2>{queues[kind]}</h2>
      <p className="metadata">{descriptions[kind]}</p>
      {page.isPending && <p role="status">Loading review queue…</p>}
      {page.isError && <Failure error={page.error} retry={() => void page.refetch()} />}
      {page.isSuccess && (page.data.items.length ? <>
        <ul className="review-list">{page.data.items.map(item => "finding" in item
          ? <li key={item.id}>
            <div className="section-heading"><h3>{item.title}</h3>
              {item.due && <span className={item.due <= today ? "match-due" : "muted"}>Due {item.due}</span>}
              {item.reviewed_at && !item.due && <span className="row-meta">Reviewed {displayDate(item.reviewed_at)}</span>}
            </div>
            {item.flags.length > 0 && <p className="queue-flags">{item.flags.join(" · ")}</p>}
            <p className="match-note">{item.note || item.finding.body}</p>
            <div className="compact-actions">
              <button className="secondary" onClick={() => setOpened(item)}>Review finding</button>
              <RefLink to={analysisUrl(id, "findings") + "&edit=" + item.id}>Edit finding</RefLink>
            </div>
          </li>
          : "anchor_id" in item ? <FlagRow id={id} key={item.id} item={item} />
          : "other_id" in item ? <li key={item.id + "-" + item.other_id}>
            <h3>{item.title} <span className="muted">#{item.id}</span> · {item.other_title} <span className="muted">#{item.other_id}</span></h3>
            <p className="queue-flags">{item.kind} · {item.reasons.join(" ")}</p>
            <div className="compact-actions">
              <RefLink to={entityUrl(id, item.id) + "&compare=" + item.other_id}>Compare evidence</RefLink>
              {item.identifier_conflict && <strong>Conflicting identifiers</strong>}
            </div>
          </li>
          : <li key={item.id}><RefLink className="queue-link" to={kind === "sources" ? originalUrl(id, item.id) :
            kind === "places" ? placeMapUrl(id, item.id) : timelineUrl(id, item.id)}>
            <span><strong>{item.title}</strong>
              {item.filename && <span className="muted"> · {item.filename} · Version {item.version}</span>}</span>
            <RightOutlined /></RefLink></li>)}</ul>
        <PageButtons page={page.data.page} size={page.data.page_size} total={page.data.counts[kind]} onChange={number => choose(kind, number)} />
      </> : <Empty title="Nothing in this queue" />)}
    </section>
    {opened && <FindingDecision key={opened.id} id={id} item={opened} close={() => setOpened(undefined)} />}
  </div>;
}
