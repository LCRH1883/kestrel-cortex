import { CloseOutlined } from "@caseorg/ui/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { App as AntApp, Button, Input, Radio, Skeleton } from "antd";
import { useEffect, useState, type ReactNode } from "react";
import { shortWhere } from "@caseorg/viewers/pdf/cite";
import { RefLink } from "@caseorg/ui/links/RefLink";
import { readerHref, type Anchor } from "@caseorg/viewers/pdf/types";
import { addAccount } from "../../chronology/types";
import { captureApi } from "./api";
import type { CaptureMode, CaptureState } from "./EventCapture";
import { NewEventCapture, passageQuote, passageSource } from "./NewEventCapture";
import "./capture.css";

/** The right panel's capture form: a new event, or more passages for an event already in the chronology. */
export function EventCapturePanel({ code, state, onClose, onRemovePassage, onMode }: {
  code: string;
  state: CaptureState;
  onClose: () => void;
  onRemovePassage: (id: number) => void;
  onMode: (mode: CaptureMode) => void;
}) {
  const list = <PassageList code={code} passages={state.passages} onRemove={onRemovePassage} />;
  return (
    <div className="capture-panel">
      <Radio.Group value={state.mode} onChange={(e) => onMode(e.target.value as CaptureMode)} aria-label="Save to"
        options={[{ value: "new", label: "New event" }, { value: "existing", label: "Add to existing event" }]} />
      {state.mode === "new" ? (
        <NewEventCapture key={state.passages[0].id} code={code} passages={state.passages} claim={state.claim}
          onDone={onClose} onCancel={onClose} passageList={list} />
      ) : (
        <ExistingEventCapture code={code} passages={state.passages} onDone={onClose} onCancel={onClose} passageList={list} />
      )}
    </div>
  );
}

/** Each passage of the event in the form, numbered, each opening where it is in the document. */
function PassageList({ code, passages, onRemove }: { code: string; passages: Anchor[]; onRemove: (id: number) => void }) {
  return (
    <div className="capture-field">
      <label>Passages · {passages.length}</label>
      <ol className="capture-passages">
        {passages.map((a) => (
          <li key={a.id}>
            <RefLink to={readerHref(code, a.label, a.version, a.page_start, a.id)}>
              {a.label} {shortWhere(a)}
            </RefLink>{" "}
            <span className="capture-passage-quote">“{passageQuote(a)}”</span>
            <Button type="text" size="small" icon={<CloseOutlined />} aria-label={`Remove passage ${a.label} ${shortWhere(a)}`}
              onClick={() => onRemove(a.id)} />
          </li>
        ))}
      </ol>
      <div className="muted capture-hint">
        Add another passage: select more text in the document and choose <b>Add to this event</b>.
      </div>
    </div>
  );
}

/** Add the passages as accounts of an event already in the chronology (five most recent first, or search). */
function ExistingEventCapture({ code, passages, onDone, onCancel, passageList }: {
  code: string;
  passages: Anchor[];
  onDone: () => void;
  onCancel: () => void;
  passageList: ReactNode;
}) {
  const qc = useQueryClient();
  const { message } = AntApp.useApp();
  const [search, setSearch] = useState("");
  const [q, setQ] = useState("");
  const [chosen, setChosen] = useState<number>();
  useEffect(() => {
    const t = window.setTimeout(() => setQ(search), 250);
    return () => window.clearTimeout(t);
  }, [search]);
  const events = useQuery({ queryKey: ["events-recent", code, q], queryFn: () => captureApi.recent(code, q) });
  const save = useMutation({
    mutationFn: async () => {
      let last;
      for (const a of passages) {
        last = await addAccount(code, chosen!, { anchor_id: a.id, source_text: passageSource(a), wording: passageQuote(a).slice(0, 10000) });
      }
      return last;
    },
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["chronology", code] });
      message.success(passages.length === 1 ? "Passage added to the event" : `${passages.length} passages added to the event`);
      onDone();
    },
    onError: (e: Error) => {
      void qc.invalidateQueries({ queryKey: ["chronology", code] });
      message.error(e.message);
    },
  });
  return (
    <form className="capture-form" onSubmit={(e) => { e.preventDefault(); if (chosen) save.mutate(); }}>
      <div className="capture-field">
        <label htmlFor="capture-event-search">Event</label>
        <Input.Search id="capture-event-search" size="small" allowClear placeholder="Search events" value={search}
          onChange={(e) => setSearch(e.target.value)} />
        <div className="muted capture-hint">{q.trim() ? "Matching events, newest first" : "Five most recent events"}</div>
        {events.isPending ? <Skeleton active title={false} /> : events.data?.length ? (
          <Radio.Group className="capture-events" value={chosen} onChange={(e) => setChosen(e.target.value)}>
            {events.data.map((ev) => (
              <Radio key={ev.id} value={ev.id}>
                <span className="capture-event-date">{ev.date_label}</span> {ev.description}
              </Radio>
            ))}
          </Radio.Group>
        ) : <div className="muted">No events found.</div>}
      </div>
      {passageList}
      <div className="capture-actions">
        <Button onClick={onCancel}>Cancel</Button>
        <Button type="primary" htmlType="submit" disabled={!chosen} loading={save.isPending}>
          {passages.length === 1 ? "Add passage" : `Add ${passages.length} passages`}
        </Button>
      </div>
    </form>
  );
}

/** "Add to existing event" outside the reader (in a dialog): one passage, no passage list. */
export function AddPassageToEvent({ code, anchor, onClose }: { code: string; anchor: Anchor; onClose: () => void }) {
  return <ExistingEventCapture code={code} passages={[anchor]} onDone={onClose} onCancel={onClose} passageList={null} />;
}
